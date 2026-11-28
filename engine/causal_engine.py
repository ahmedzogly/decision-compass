"""Causal impact tracing engine for Decision Compass (ADR-001).

Replaces a heavyweight graph database (Neo4j) in the MVP with a deterministic,
structured ontology traversal over `config/causal_ontology.json`, linking
macroeconomic shocks directly to `config/fiscal_assumptions.json` parameters.
"""

from __future__ import annotations

import json
import re
from collections import deque
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from engine.fiscal_engine import DEFAULT_CONFIG_PATH, load_assumptions

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ONTOLOGY_PATH = PROJECT_ROOT / "config" / "causal_ontology.json"

_ARABIC_NORM_MAP = str.maketrans(
    {
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ة": "ه",
        "ى": "ي",
        "ـ": "",
    }
)


def _normalize_node_text(text: str) -> str:
    cleaned = text.strip().lower().translate(_ARABIC_NORM_MAP)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned


class CausalEdge(BaseModel):
    id: str
    source_node: str
    relation: str
    target_node: str
    track: str
    direction: str
    config_param_ref: str | None = None


class AffectedNode(BaseModel):
    node: str
    depth: int
    from_node: str
    relation_id: str
    relation: str
    track: str
    step_direction: str
    cumulative_direction: str
    config_param_ref: str | None = None


class LinkedParameterInfo(BaseModel):
    param_name: str
    value: Any
    unit: str | None = None
    status: str
    provenance_tag: str


class CausalTraceResult(BaseModel):
    query_node: str
    resolved_start_node: str
    max_depth: int
    tracks_involved: list[str] = Field(default_factory=list)
    affected_nodes: list[AffectedNode] = Field(default_factory=list)
    edges_traversed: list[CausalEdge] = Field(default_factory=list)
    linked_config_parameters: dict[str, LinkedParameterInfo] = Field(default_factory=dict)


def load_causal_ontology(ontology_path: Path | str = DEFAULT_ONTOLOGY_PATH) -> dict[str, Any]:
    """Load the structured causal ontology JSON."""
    path = Path(ontology_path)
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


class CausalEngine:
    """Traverses `causal_ontology.json` and resolves linked fiscal engine parameters."""

    def __init__(
        self,
        ontology_path: Path | str = DEFAULT_ONTOLOGY_PATH,
        assumptions_path: Path | str = DEFAULT_CONFIG_PATH,
    ) -> None:
        self.ontology_path = Path(ontology_path)
        self.assumptions_path = Path(assumptions_path)
        self._ontology = load_causal_ontology(self.ontology_path)
        self._assumptions = load_assumptions(self.assumptions_path)
        self._edges = [CausalEdge(**item) for item in self._ontology.get("relations", [])]

    def _all_canonical_nodes(self) -> list[str]:
        seen: dict[str, None] = {}
        for edge in self._edges:
            seen.setdefault(edge.source_node, None)
            seen.setdefault(edge.target_node, None)
        return list(seen.keys())

    def resolve_node(self, query_node: str) -> str:
        """Resolve an Arabic/English node query or alias to a canonical node name."""
        norm_query = _normalize_node_text(query_node)
        if not norm_query:
            raise ValueError("Start node cannot be empty.")

        canonical_nodes = self._all_canonical_nodes()

        # 1. Exact canonical match
        for node in canonical_nodes:
            if _normalize_node_text(node) == norm_query:
                return node

        # 2. Alias lookup
        aliases: dict[str, list[str]] = self._ontology.get("node_aliases", {})
        for canonical, alias_list in aliases.items():
            if _normalize_node_text(canonical) == norm_query:
                return canonical
            for alias in alias_list:
                if _normalize_node_text(alias) == norm_query:
                    return canonical

        # 3. Substring match against canonical nodes or aliases
        for node in canonical_nodes:
            norm_node = _normalize_node_text(node)
            if norm_query in norm_node or norm_node in norm_query:
                return node
        for canonical, alias_list in aliases.items():
            for alias in alias_list:
                norm_alias = _normalize_node_text(alias)
                if len(norm_query) >= 3 and (norm_query in norm_alias or norm_alias in norm_query):
                    return canonical

        raise ValueError(
            f"Unknown causal node '{query_node}'. Available root nodes include: "
            f"{', '.join(canonical_nodes[:6])}"
        )

    def _resolve_param_metadata(self, param_name: str) -> LinkedParameterInfo | None:
        tags = self._assumptions.get("provenance_tags", {})
        official_tag = tags.get("official", "[مستخرج من مصدر رسمي]")
        assumption_tag = tags.get("assumption", "[افتراض قابل للتعديل]")

        for section in ("base_parameters", "elasticities"):
            section_dict = self._assumptions.get(section, {})
            if param_name in section_dict:
                entry = section_dict[param_name]
                status = entry.get("status", "UNKNOWN")
                tag = (
                    official_tag
                    if status in ("VERIFIED_FROM_UPLOADED_FILE", "VERIFIED_PUBLIC_REPORTS")
                    else assumption_tag
                )
                val = (
                    entry.get("value")
                    if entry.get("value") is not None
                    else entry.get("fallback_value")
                )
                return LinkedParameterInfo(
                    param_name=param_name,
                    value=val,
                    unit=entry.get("unit"),
                    status=status,
                    provenance_tag=tag,
                )
        return None

    @staticmethod
    def _combine_direction(parent_dir: str, step_dir: str) -> str:
        if parent_dir == step_dir:
            return "positive"
        return "negative"

    def trace_impact(self, start_node: str, max_depth: int = 4) -> dict[str, Any]:
        """BFS traversal of downstream causal impacts up to `max_depth`."""
        if max_depth < 1:
            raise ValueError("max_depth must be >= 1")

        resolved_start = self.resolve_node(start_node)
        adjacency: dict[str, list[CausalEdge]] = {}
        for edge in self._edges:
            adjacency.setdefault(edge.source_node, []).append(edge)

        queue: deque[tuple[str, int, str, set[str]]] = deque(
            [(resolved_start, 0, "positive", {resolved_start})]
        )
        affected_nodes: list[AffectedNode] = []
        traversed_edges: dict[str, CausalEdge] = {}
        tracks: list[str] = []
        linked_params: dict[str, LinkedParameterInfo] = {}

        # Deduplicate node visits by keeping shortest / distinct relation arrivals
        visited_pairs: set[tuple[str, str]] = set()

        while queue:
            current_node, depth, cum_dir, path_nodes = queue.popleft()
            if depth >= max_depth:
                continue

            for edge in adjacency.get(current_node, []):
                if edge.target_node in path_nodes:
                    continue

                next_dir = self._combine_direction(cum_dir, edge.direction)
                pair_key = (edge.id, edge.target_node)
                if pair_key not in visited_pairs:
                    visited_pairs.add(pair_key)
                    affected_nodes.append(
                        AffectedNode(
                            node=edge.target_node,
                            depth=depth + 1,
                            from_node=edge.source_node,
                            relation_id=edge.id,
                            relation=edge.relation,
                            track=edge.track,
                            step_direction=edge.direction,
                            cumulative_direction=next_dir,
                            config_param_ref=edge.config_param_ref,
                        )
                    )
                    traversed_edges[edge.id] = edge
                    if edge.track not in tracks:
                        tracks.append(edge.track)
                    if edge.config_param_ref and edge.config_param_ref not in linked_params:
                        meta = self._resolve_param_metadata(edge.config_param_ref)
                        if meta is not None:
                            linked_params[edge.config_param_ref] = meta

                queue.append(
                    (
                        edge.target_node,
                        depth + 1,
                        next_dir,
                        path_nodes | {edge.target_node},
                    )
                )

        return CausalTraceResult(
            query_node=start_node,
            resolved_start_node=resolved_start,
            max_depth=max_depth,
            tracks_involved=tracks,
            affected_nodes=affected_nodes,
            edges_traversed=list(traversed_edges.values()),
            linked_config_parameters=linked_params,
        ).model_dump()


_default_causal_engine = CausalEngine()


def trace_impact(start_node: str, max_depth: int = 4) -> dict[str, Any]:
    """Trace causal impact from `start_node` up to `max_depth` steps."""
    return _default_causal_engine.trace_impact(start_node=start_node, max_depth=max_depth)
