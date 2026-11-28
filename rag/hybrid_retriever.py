"""Lightweight local Hybrid Retriever (BM25 + TF-IDF Subword/Word Vector Search).

On-Premise Ready (no external APIs or Docker dependencies):
- Combines Okapi BM25 (exact lexical/code matching) with scikit-learn TF-IDF
  cosine similarity over normalized bilingual word + character n-grams.
- Enforces strict metadata filtering (`issuer`, `doc_date`, `target_year`, `page`)
  while preserving both `pdf_page` and `printed_page` to prevent year/column mix-ups.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel, Field
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from engine.guardrail import normalize_arabic_digits

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_EXTRACTS_PATH = PROJECT_ROOT / "data" / "extracted" / "source_extracts.json"
DEFAULT_RAW_DIR = PROJECT_ROOT / "data" / "raw"

_ARABIC_DIACRITICS = re.compile(r"[\u064B-\u065F\u0670\u0640]")
_ARABIC_CHAR_NORM = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ة": "ه", "ى": "ي"})
_TOKEN_RE = re.compile(r"[A-Za-z0-9\u0600-\u06FF]+(?:/[A-Za-z0-9\u0600-\u06FF]+)?")


def normalize_year_label(year_str: str | None) -> str | None:
    """Canonicalize fiscal year strings such as '2026/2027' -> '2026/27'."""
    if year_str is None:
        return None
    s = normalize_arabic_digits(year_str.strip()).replace("-", "/")
    m = re.match(r"^(\d{4})/(\d{4})$", s)
    if m:
        return f"{m.group(1)}/{m.group(2)[2:]}"
    m2 = re.match(r"^fy\s*(\d{2})[/]?(\d{2})$", s.lower())
    if m2:
        return f"20{m2.group(1)}/{m2.group(2)}"
    return s


def normalize_for_indexing(text: str) -> str:
    """Normalize Arabic/English text and digits for deterministic indexing."""
    txt = normalize_arabic_digits(text)
    txt = _ARABIC_DIACRITICS.sub("", txt)
    txt = txt.translate(_ARABIC_CHAR_NORM).lower()
    return txt


def tokenize(text: str) -> list[str]:
    """Tokenize normalized bilingual text while preserving codes like 24/98 and 2026/27."""
    norm = normalize_for_indexing(text)
    tokens = _TOKEN_RE.findall(norm)
    expanded: list[str] = []
    for tok in tokens:
        expanded.append(tok)
        # Strip common Arabic definite article prefix 'ال' to boost lexical recall
        if len(tok) > 4 and tok.startswith("ال"):
            expanded.append(tok[2:])
    return expanded


class DocumentChunk(BaseModel):
    """Indexed chunk with mandatory provenance and temporal metadata."""

    chunk_id: str
    text: str
    issuer: str
    doc_id: str
    source_file: str
    doc_date: str
    target_year: str
    page: int
    pdf_page: int
    printed_page: int | None = None
    indicator: str | None = None
    value: float | dict[str, Any] | None = None
    unit: str | None = None
    provenance_tag: str = "[مستخرج من مصدر رسمي]"
    extra_metadata: dict[str, Any] = Field(default_factory=dict)


class OkapiBM25:
    """Pure-Python Okapi BM25 scorer over pre-tokenized documents."""

    def __init__(self, tokenized_docs: list[list[str]], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.n_docs = len(tokenized_docs)
        self.doc_lens = [len(d) for d in tokenized_docs]
        self.avgdl = (sum(self.doc_lens) / self.n_docs) if self.n_docs else 1.0
        self.term_freqs: list[Counter[str]] = [Counter(d) for d in tokenized_docs]

        df: Counter[str] = Counter()
        for tf in self.term_freqs:
            for term in tf.keys():
                df[term] += 1

        self.idf: dict[str, float] = {}
        for term, freq in df.items():
            self.idf[term] = math.log(1.0 + (self.n_docs - freq + 0.5) / (freq + 0.5))

    def score_all(self, query_tokens: list[str]) -> np.ndarray:
        scores = np.zeros(self.n_docs, dtype=float)
        if not self.n_docs or not query_tokens:
            return scores

        for idx, tf in enumerate(self.term_freqs):
            dl = self.doc_lens[idx]
            denom_const = self.k1 * (1.0 - self.b + self.b * (dl / max(self.avgdl, 1e-9)))
            doc_score = 0.0
            for q in query_tokens:
                f = tf.get(q, 0)
                if f == 0:
                    continue
                idf = self.idf.get(q, 0.0)
                doc_score += idf * (f * (self.k1 + 1.0)) / (f + denom_const)
            scores[idx] = doc_score
        return scores


class HybridRetriever:
    """Hybrid BM25 + TF-IDF n-gram vector retriever with strict metadata filters."""

    def __init__(
        self,
        extracts_path: Path | str = DEFAULT_EXTRACTS_PATH,
        raw_dir: Path | str = DEFAULT_RAW_DIR,
        include_raw_pdf_snippets: bool = True,
        bm25_weight: float = 0.55,
    ) -> None:
        self.extracts_path = Path(extracts_path)
        self.raw_dir = Path(raw_dir)
        self.bm25_weight = bm25_weight
        self.chunks: list[DocumentChunk] = []

        self._build_corpus(include_raw_pdf_snippets=include_raw_pdf_snippets)
        self._fit_indices()

    def _build_corpus(self, include_raw_pdf_snippets: bool = True) -> None:
        with self.extracts_path.open("r", encoding="utf-8") as f:
            extracts = json.load(f)

        # 1. IMF Table 3b verified extracts (24/98 vs 26/69)
        imf_data = extracts.get("imf_table3b_budget_sector_pct_gdp", {})
        imf_reports_meta = [
            (
                "report_24_98",
                "IMF Country Report 24/98",
                "1egyea2024001IMF Country Report No. 2498 — المراجعة الأولى والثانية لبرنامج مصر (أبريل 2024.pdf",
            ),
            (
                "report_26_69",
                "IMF Country Report 26/69",
                "002-article-A001-en.pdf",
            ),
        ]
        indicator_labels = {
            "fuel_subsidy": (
                "fuel_subsidy_pct_gdp",
                "دعم الوقود والمواد البترولية كنسبة من الناتج المحلي (Fuel subsidy % of GDP)",
            ),
            "interest": (
                "interest_pct_gdp",
                "مدفوعات الفوائد لقطاع الموازنة كنسبة من الناتج المحلي (Interest payments % of GDP)",
            ),
            "overall_balance": (
                "overall_balance_pct_gdp",
                "العجز الكلي / الرصيد الكلي لقطاع الموازنة كنسبة من الناتج المحلي (Overall fiscal balance % of GDP)",
            ),
        }

        for key, doc_id, filename in imf_reports_meta:
            rep = imf_data.get(key, {})
            if not rep:
                continue
            pdf_page = int(rep["pdf_page"])
            printed_page = int(rep["printed_page"])
            published = str(rep["published"])
            fy_vals = rep.get("fy2026_27", {})

            for raw_ind, (canon_ind, desc) in indicator_labels.items():
                if raw_ind not in fy_vals:
                    continue
                val = float(fy_vals[raw_ind])
                text = (
                    f"{doc_id} ({published}) — Table 3b Egypt Budget Sector Operations "
                    f"for target year 2026/27 (السنة المالية 2026/27): {desc} = {val}% of GDP "
                    f"(pdf page {pdf_page}, printed page {printed_page})."
                )
                self.chunks.append(
                    DocumentChunk(
                        chunk_id=f"imf_{key}_{canon_ind}_2026_27",
                        text=text,
                        issuer="IMF",
                        doc_id=doc_id,
                        source_file=filename,
                        doc_date=published,
                        target_year="2026/27",
                        page=pdf_page,
                        pdf_page=pdf_page,
                        printed_page=printed_page,
                        indicator=canon_ind,
                        value=val,
                        unit="percent_of_GDP",
                    )
                )

        # 2. MoF Section 5 — Budget-sector debt June 2025
        sec5_debt = extracts.get("sec5_budget_sector_debt_june2025", {})
        if sec5_debt:
            p = int(sec5_debt["pdf_page"])
            self.chunks.append(
                DocumentChunk(
                    chunk_id="mof_sec5_debt_jun2025",
                    text=(
                        f"وزارة المالية — القسم الخامس الدين الحكومي وهيكل المديونية (يونيو 2025، صفحة PDF {p}): "
                        f"إجمالي دين أجهزة الموازنة = {sec5_debt['total']} مليون جنيه "
                        f"({sec5_debt['total_pct_gdp']}% من الناتج المحلي)، موزع بين دين محلي "
                        f"{sec5_debt['domestic']} مليون جنيه ودين خارجي {sec5_debt['external']} مليون جنيه."
                    ),
                    issuer="MoF",
                    doc_id="القسم الخامس - الدين الحكومي وهيكل المديونية",
                    source_file=sec5_debt["file"],
                    doc_date="2026-10",
                    target_year="2024/25",
                    page=p,
                    pdf_page=p,
                    printed_page=34,
                    indicator="budget_sector_debt_egp_m",
                    value=sec5_debt,
                    unit="EGP_million",
                )
            )

        # 3. MoF Section 5 — External debt in USD millions (2020..2025)
        sec5_ext = extracts.get("sec5_external_debt_usd_m", {})
        if sec5_ext:
            pdf_p = int(sec5_ext["pdf_page"])
            pr_p = int(sec5_ext["printed_page"])
            for yr, row in sec5_ext.get("by_year_june", {}).items():
                fy_label = f"{int(yr)-1}/{yr[2:]}"
                self.chunks.append(
                    DocumentChunk(
                        chunk_id=f"mof_sec5_ext_debt_usd_{yr}",
                        text=(
                            f"وزارة المالية — جدول تطور الدين الخارجي لأجهزة الموازنة في 30 يونيو {yr} "
                            f"(السنة المالية {fy_label}، صفحة PDF {pdf_p} / مطبوع {pr_p}): "
                            f"إجمالي الدين الخارجي = {row['total']} مليون دولار أمريكي "
                            f"(ثنائي {row['bilateral']}، مؤسسات دولية {row['intl_orgs']}، "
                            f"سندات {row['bonds']}، نادي باريس {row['paris_club']})."
                        ),
                        issuer="MoF",
                        doc_id="القسم الخامس - الدين الحكومي وهيكل المديونية",
                        source_file=sec5_ext["file"],
                        doc_date="2026-10",
                        target_year=fy_label,
                        page=pdf_p,
                        pdf_page=pdf_p,
                        printed_page=pr_p,
                        indicator="external_debt_usd_m",
                        value=row["total"],
                        unit="USD_million",
                        extra_metadata={"components": row},
                    )
                )

        # 4. MoF Section 5 — Average debt life
        sec5_life = extracts.get("sec5_avg_debt_life_years", {})
        if sec5_life:
            pdf_p = int(sec5_life["pdf_page"])
            pr_p = int(sec5_life["printed_page"])
            self.chunks.append(
                DocumentChunk(
                    chunk_id="mof_sec5_avg_debt_life",
                    text=(
                        f"وزارة المالية — القسم الخامس متوسط عمر محفظة الدين الحكومي "
                        f"(صفحة PDF {pdf_p} / مطبوع {pr_p}): متوسط عمر المحفظة في 2024/25 بلغ "
                        f"{sec5_life['fy2425']} سنة مقابل {sec5_life['fy2324']} سنة في 2023/24."
                    ),
                    issuer="MoF",
                    doc_id="القسم الخامس - الدين الحكومي وهيكل المديونية",
                    source_file=sec5_life["file"],
                    doc_date="2026-10",
                    target_year="2024/25",
                    page=pdf_p,
                    pdf_page=pdf_p,
                    printed_page=pr_p,
                    indicator="avg_debt_life_years",
                    value=sec5_life["fy2425"],
                    unit="years",
                )
            )

        # 5. MoF Excel Sheets (Sheet 11 & 14b)
        xlsx_entries = [
            ("xlsx_sheet11_fy2425_actual", "2024/25", "الأداء الفعلي للموازنة 2024/25"),
            ("xlsx_sheet11_fy2526_budget", "2025/26", "موازنة العام المالي 2025/26"),
            ("xlsx_sheet11_fy2627_jul_aug_actual", "2026/27", "الأداء الفعلي يوليو-أغسطس 2026/27"),
        ]
        for key, fy, label_ar in xlsx_entries:
            d = extracts.get(key)
            if not d:
                continue
            sheet_num = int(d["sheet"])
            self.chunks.append(
                DocumentChunk(
                    chunk_id=f"mof_{key}",
                    text=(
                        f"وزارة المالية — جداول مؤشرات المالية العامة ورقة {sheet_num} ({label_ar}، السنة المالية {fy}): "
                        f"الإيرادات {d['revenue']} مليون جنيه، المصروفات {d['expenditure']} مليون جنيه، "
                        f"الفوائد {d['interest']} مليون جنيه، الدعم والمنح {d['subsidies_grants_social']} مليون جنيه، "
                        f"الرصيد الكلي {d['overall_balance']} مليون جنيه."
                    ),
                    issuer="MoF",
                    doc_id=f"جداول مؤشرات المالية العامة - ورقة {sheet_num}",
                    source_file=d["file"],
                    doc_date="2026-10",
                    target_year=fy,
                    page=sheet_num,
                    pdf_page=sheet_num,
                    printed_page=None,
                    indicator="fiscal_summary",
                    value=d,
                    unit="EGP_million",
                )
            )

        # 6. Raw PDF excerpts from IMF 24/98 and IMF 26/69 (preserving pdf_page & printed_page)
        if include_raw_pdf_snippets:
            self._index_raw_imf_pages()

    def _index_raw_imf_pages(self) -> None:
        """Extract key Table 3b and macroeconomic pages directly from the two IMF PDFs."""
        try:
            from pypdf import PdfReader
        except ImportError:
            return

        imf_pdf_specs = [
            {
                "glob": "*2498*.pdf",
                "doc_id": "IMF Country Report 24/98",
                "doc_date": "2024-04",
                # (pdf_page, printed_page, target_year)
                "pages": [
                    (34, 30, "2026/27"),
                    (33, 29, "2026/27"),
                    (28, 24, "2024/25"),
                ],
            },
            {
                "glob": "002-article-A001-en.pdf",
                "doc_id": "IMF Country Report 26/69",
                "doc_date": "2026-02",
                "pages": [
                    (28, 33, "2026/27"),
                    (27, 32, "2026/27"),
                    (34, 39, "2026/27"),
                ],
            },
        ]

        for spec in imf_pdf_specs:
            matches = list(self.raw_dir.glob(spec["glob"]))
            if not matches:
                continue
            pdf_path = matches[0]
            try:
                reader = PdfReader(str(pdf_path))
            except Exception:
                continue

            for pdf_page, printed_page, target_year in spec["pages"]:
                if pdf_page > len(reader.pages):
                    continue
                raw_txt = (reader.pages[pdf_page - 1].extract_text() or "").strip()
                if not raw_txt:
                    continue
                compact = re.sub(r"\s+", " ", raw_txt)[:1200]
                self.chunks.append(
                    DocumentChunk(
                        chunk_id=f"raw_{spec['doc_id'].replace(' ', '_')}_p{pdf_page}",
                        text=f"[{spec['doc_id']} | pdf_page={pdf_page} | printed_page={printed_page}] {compact}",
                        issuer="IMF",
                        doc_id=spec["doc_id"],
                        source_file=pdf_path.name,
                        doc_date=spec["doc_date"],
                        target_year=target_year,
                        page=pdf_page,
                        pdf_page=pdf_page,
                        printed_page=printed_page,
                        indicator="raw_pdf_excerpt",
                    )
                )

    def _fit_indices(self) -> None:
        normalized_texts = [normalize_for_indexing(c.text) for c in self.chunks]
        tokenized_docs = [tokenize(c.text) for c in self.chunks]

        self._bm25 = OkapiBM25(tokenized_docs)
        self._vectorizer = TfidfVectorizer(
            analyzer="char_wb",
            ngram_range=(3, 5),
            min_df=1,
            sublinear_tf=True,
        )
        self._tfidf_matrix = (
            self._vectorizer.fit_transform(normalized_texts) if normalized_texts else None
        )

    def search(
        self,
        query: str,
        issuer: str | None = None,
        doc_date: str | None = None,
        target_year: str | None = None,
        page: int | None = None,
        top_k: int = 5,
    ) -> list[dict[str, Any]]:
        """Execute hybrid BM25 + semantic n-gram search with mandatory metadata filtering."""
        if not self.chunks:
            return []

        norm_issuer = issuer.strip().lower() if issuer else None
        norm_date = doc_date.strip() if doc_date else None
        norm_year = normalize_year_label(target_year) if target_year else None

        candidate_indices: list[int] = []
        for idx, chunk in enumerate(self.chunks):
            if norm_issuer and chunk.issuer.lower() != norm_issuer:
                continue
            if norm_date and not chunk.doc_date.startswith(norm_date):
                continue
            if norm_year and normalize_year_label(chunk.target_year) != norm_year:
                continue
            if page is not None and chunk.pdf_page != page and chunk.printed_page != page:
                continue
            candidate_indices.append(idx)

        if not candidate_indices:
            return []

        q_tokens = tokenize(query)
        bm25_raw = self._bm25.score_all(q_tokens)

        norm_query = normalize_for_indexing(query)
        if self._tfidf_matrix is not None and norm_query:
            q_vec = self._vectorizer.transform([norm_query])
            sem_raw = cosine_similarity(q_vec, self._tfidf_matrix).ravel()
        else:
            sem_raw = np.zeros(len(self.chunks), dtype=float)

        # Normalize BM25 over candidate set to [0, 1]
        cand_bm25 = bm25_raw[candidate_indices]
        max_bm25 = float(np.max(cand_bm25)) if len(cand_bm25) else 0.0
        bm25_norm = (cand_bm25 / max_bm25) if max_bm25 > 0 else np.zeros_like(cand_bm25)

        cand_sem = sem_raw[candidate_indices]
        max_sem = float(np.max(cand_sem)) if len(cand_sem) else 0.0
        sem_norm = (cand_sem / max_sem) if max_sem > 0 else np.zeros_like(cand_sem)

        hybrid_scores = self.bm25_weight * bm25_norm + (1.0 - self.bm25_weight) * sem_norm

        ranked_order = np.argsort(-hybrid_scores)[: max(1, top_k)]
        results: list[dict[str, Any]] = []
        for pos in ranked_order:
            doc_idx = candidate_indices[int(pos)]
            chunk = self.chunks[doc_idx]
            results.append(
                {
                    "chunk_id": chunk.chunk_id,
                    "score": round(float(hybrid_scores[int(pos)]), 4),
                    "bm25_score": round(float(bm25_raw[doc_idx]), 4),
                    "semantic_score": round(float(sem_raw[doc_idx]), 4),
                    "text": chunk.text,
                    "metadata": {
                        "issuer": chunk.issuer,
                        "doc_id": chunk.doc_id,
                        "source_file": chunk.source_file,
                        "doc_date": chunk.doc_date,
                        "target_year": chunk.target_year,
                        "page": chunk.page,
                        "pdf_page": chunk.pdf_page,
                        "printed_page": chunk.printed_page,
                        "indicator": chunk.indicator,
                        "value": chunk.value,
                        "unit": chunk.unit,
                        "provenance_tag": chunk.provenance_tag,
                    },
                }
            )
        return results


_default_retriever: HybridRetriever | None = None


def get_default_retriever() -> HybridRetriever:
    """Lazy singleton for the default HybridRetriever."""
    global _default_retriever
    if _default_retriever is None:
        _default_retriever = HybridRetriever()
    return _default_retriever
