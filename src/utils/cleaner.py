"""Transformation module for Individual Report data cleaning."""

import re
import pandas as pd


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
_COLS_TO_DROP = ["q_type", "q", "bonus?", "difficulty", "answer", "answer_match"]
_DATE_COLS = ["attempt_start", "attempt_end"]
_DATE_FORMAT = "%d/%m/%Y %H:%M"
MAX_ATTEMPTS = 3


def sort_exam_key(name: str) -> tuple[int, int]:
    """Parse a filename like '202510_1.xlsx' into (cohort, attempt)."""
    cohort, attempt = name.replace(".xlsx", "").split("_", 1)
    return int(cohort), int(attempt)


# ---------------------------------------------------------------------------
# Single-file cleaning
# ---------------------------------------------------------------------------

def clean(df: pd.DataFrame) -> pd.DataFrame:
    """Clean a single raw exam DataFrame and return a tidy copy."""
    temp = df.copy()

    # Drop unnamed / Puntaje columns
    extra = [c for c in temp.columns if str(c).startswith(("Unnamed", "Puntaje"))]
    temp.drop(columns=extra, inplace=True)

    # Normalise column names
    temp.columns = (
        temp.columns.str.replace(" ", "_", regex=False)
        .str.replace("#", "", regex=False)
        .str.replace(":", "", regex=False)
        .str.lower()
        .str.rstrip("_")
    )

    # Parse dates
    for col in _DATE_COLS:
        if col in temp.columns:
            temp[col] = pd.to_datetime(
                temp[col], format=_DATE_FORMAT, dayfirst=True, errors="coerce"
            )

    # Identify section-header rows
    section_mask = (
        temp["q_title"]
        .astype(str)
        .str.match(r"^\s*Secci[oó]n\b", case=False, na=False)
    )

    # Drop rows where both q_type and q are NaN (except section headers)
    drop_mask = temp["q_type"].isna() & temp["q"].isna() & ~section_mask
    temp = temp.loc[~drop_mask].copy()

    # Extract section numbers from header rows
    student_col = "org_defined_id" if "org_defined_id" in temp.columns else None
    section_numbers = pd.to_numeric(
        temp["q_title"]
        .astype(str)
        .str.extract(r"(?i)^\s*Secci[oó]n\s+(\d+)\b")[0],
        errors="coerce",
    )
    temp["_section_number"] = section_numbers

    # Remove duplicate section headers per student
    if student_col:
        dup = section_mask & temp.duplicated(
            subset=[student_col, "_section_number"], keep="first"
        )
    else:
        dup = section_mask & temp.duplicated(subset=["_section_number"], keep="first")
    temp = temp.loc[~dup].copy()

    # Forward-fill section number within each student
    if student_col:
        temp["section"] = (
            temp.groupby(student_col, dropna=False)["_section_number"]
            .ffill()
            .astype("Int64")
        )
    else:
        temp["section"] = temp["_section_number"].ffill().astype("Int64")
    temp.drop(columns=["_section_number"], inplace=True)

    # Drop useless columns
    temp.drop(columns=_COLS_TO_DROP, inplace=True, errors="ignore")

    # Rename identifier
    if "org_defined_id" in temp.columns:
        temp["codigo"] = temp.pop("org_defined_id")

    # Remove duplicate q_text per student
    temp = temp.loc[~temp.duplicated(subset=["q_text", "codigo"], keep="first")].copy()

    # Drop rows missing score/out_of
    score_cols = [c for c in ["score", "out_of"] if c in temp.columns]
    if score_cols:
        temp = temp.dropna(subset=score_cols).copy()

    temp.drop(columns=["q_title"], inplace=True, errors="ignore")
    return temp


# ---------------------------------------------------------------------------
# Cohort-level summaries
# ---------------------------------------------------------------------------

def _first_notna(series: pd.Series):
    valid = series.dropna()
    return valid.iloc[0] if not valid.empty else pd.NA


def _sort_metric(col_name: str) -> tuple:
    if col_name == "codigo":
        return (0, 0, 0)
    if col_name in {"usuario", "nombre", "apellido", "email"}:
        return ({"usuario": 1, "nombre": 2, "apellido": 3, "email": 4}[col_name], 0, 0)

    m = re.match(r"^nota_s(\d+)_p(\d+)$", col_name)
    if m:
        sec, att = map(int, m.groups())
        return (5, att, sec)

    m = re.match(r"^nota_total_p(\d+)$", col_name)
    if m:
        return (6, int(m.group(1)), 0)

    m = re.match(r"^tiempo_minutos_p(\d+)$", col_name)
    if m:
        return (7, int(m.group(1)), 0)

    return (9, 0, 0)


def build_cohort_student_summaries(
    clean_data: dict[str, pd.DataFrame],
    max_attempts: int = MAX_ATTEMPTS,
) -> dict[int, pd.DataFrame]:
    """Build one summary DataFrame per cohort from cleaned exam data.

    Parameters
    ----------
    clean_data : dict mapping filename (e.g. '202510_1.xlsx') to cleaned DF.
    max_attempts : maximum attempt number to include (default 3).

    Returns
    -------
    dict mapping cohort id (int) to a wide summary DataFrame.
    """
    records: list[pd.DataFrame] = []

    for exam_key, df in clean_data.items():
        cohort, attempt = sort_exam_key(exam_key)
        if attempt > max_attempts:
            continue

        required = {"codigo", "section", "score", "out_of"}
        if not required.issubset(df.columns):
            continue

        temp = df.copy()
        temp["score"] = pd.to_numeric(temp["score"], errors="coerce")
        temp["out_of"] = pd.to_numeric(temp["out_of"], errors="coerce")
        temp["section"] = pd.to_numeric(temp["section"], errors="coerce")

        for opt in ("username", "firstname", "lastname", "email", "attempt_start", "attempt_end"):
            if opt not in temp.columns:
                temp[opt] = pd.NA

        temp["cohorte"] = cohort
        temp["aparicion"] = attempt
        records.append(
            temp[
                [
                    "cohorte", "aparicion", "codigo", "username", "firstname",
                    "lastname", "email", "attempt_start", "attempt_end", "section",
                    "score", "out_of",
                ]
            ]
        )

    if not records:
        return {}

    long_df = pd.concat(records, ignore_index=True)
    cohort_summaries: dict[int, pd.DataFrame] = {}

    for cohort, cohort_df in long_df.groupby("cohorte", sort=True):
        cohort_df = cohort_df.copy()
        cohort_df["attempt_start"] = pd.to_datetime(cohort_df["attempt_start"], errors="coerce")
        cohort_df["attempt_end"] = pd.to_datetime(cohort_df["attempt_end"], errors="coerce")

        # Student identity
        student_info = (
            cohort_df.groupby("codigo", as_index=False)
            .agg(
                usuario=("username", _first_notna),
                nombre=("firstname", _first_notna),
                apellido=("lastname", _first_notna),
                email=("email", _first_notna),
            )
            .set_index("codigo")
        )

        # Section grades
        section_scores = (
            cohort_df.dropna(subset=["section"])
            .groupby(["codigo", "aparicion", "section"], as_index=False)
            .agg(section_score=("score", "sum"), section_out_of=("out_of", "sum"))
        )
        section_scores = section_scores[section_scores["section_out_of"] > 0].copy()
        section_scores["section_grade"] = (
            section_scores["section_score"] / section_scores["section_out_of"]
        ) * 100
        section_scores["section"] = section_scores["section"].astype(int)
        section_scores["metric"] = (
            "nota_s" + section_scores["section"].astype(str)
            + "_p" + section_scores["aparicion"].astype(int).astype(str)
        )
        section_wide = section_scores.pivot_table(
            index="codigo", columns="metric", values="section_grade", aggfunc="first"
        )

        # Overall scores
        totals = section_scores.groupby(["codigo", "aparicion"], as_index=False).agg(
            total_score=("section_grade", "mean")
        )
        totals["metric_score"] = "nota_total_p" + totals["aparicion"].astype(int).astype(str)
        total_score_wide = totals.pivot_table(
            index="codigo", columns="metric_score", values="total_score", aggfunc="first"
        )

        # Time taken
        time_taken = (
            cohort_df.dropna(subset=["attempt_start", "attempt_end"])
            .groupby(["codigo", "aparicion"], as_index=False)
            .agg(min_start=("attempt_start", "min"), max_end=("attempt_end", "max"))
        )
        time_taken["time_taken_minutes"] = (
            (time_taken["max_end"] - time_taken["min_start"]).dt.total_seconds() / 60
        )
        time_taken["metric_time"] = (
            "tiempo_minutos_p" + time_taken["aparicion"].astype(int).astype(str)
        )
        time_wide = time_taken.pivot_table(
            index="codigo", columns="metric_time", values="time_taken_minutes", aggfunc="first"
        )

        # Join everything
        summary = (
            student_info.join(section_wide, how="outer")
            .join(total_score_wide, how="outer")
            .join(time_wide, how="outer")
        )
        summary = summary.reset_index()
        summary = summary[sorted(summary.columns, key=_sort_metric)]
        cohort_summaries[cohort] = summary

    return cohort_summaries
