"""Translate the Portuguese values in a scraper output file (CSV or JSON) to English.

Only the descriptive columns are translated, with a fixed glossary (no internet needed):
    legal_nature, publication_type
Company names, entity names and addresses are proper names and are kept as they are.
publication_content (free text) is translated only with --content (uses deep-translator / Google Translate).

Writes <name>_en.csv / <name>_en.json next to the input; the original file is not changed.

Usage:
    python translate_output.py output/publications_20261111_20261210.csv
    python translate_output.py output/publications_20261111_20261210.json --content
"""
import argparse
import csv
import json
import re
import sys
import unicodedata
from pathlib import Path


def key(text: str) -> str:
    """Case/accent/space-insensitive lookup key."""
    t = unicodedata.normalize("NFKD", text or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    return re.sub(r"\s+", " ", t).strip()


LEGAL_NATURE = {
    "sociedade por quotas": "Private Limited Company (Lda.)",
    "sociedade unipessoal por quotas": "Single-Member Private Limited Company (Unipessoal Lda.)",
    "sociedade anonima": "Public Limited Company (S.A.)",
    "representacao permanente": "Permanent Establishment (Branch of Foreign Company)",
    "sociedade em nome colectivo": "General Partnership",
    "sociedade em nome coletivo": "General Partnership",
    "sociedade em comandita simples": "Limited Partnership",
    "sociedade em comandita por accoes": "Partnership Limited by Shares",
    "sociedade em comandita por acoes": "Partnership Limited by Shares",
    "cooperativa": "Cooperative",
    "associacao": "Association",
    "fundacao": "Foundation",
    "estabelecimento individual de responsabilidade limitada": "Individual Limited Liability Establishment (EIRL)",
    "agrupamento complementar de empresas": "Complementary Group of Companies (ACE)",
    "agrupamento europeu de interesse economico": "European Economic Interest Grouping (EEIG)",
    "sociedade civil sob forma comercial": "Civil Company in Commercial Form",
    "empresa publica": "Public Enterprise",
    "entidade publica empresarial": "Public Business Entity (E.P.E.)",
}

PUBLICATION_TYPE = {
    "prestacao de contas individual": "Individual Accounts Filing",
    "prestacao de contas consolidadas": "Consolidated Accounts Filing",
    "convocatoria": "Notice of Meeting",
    "alteracao de estatutos de associacao/fundacao": "Amendment of Articles of Association/Foundation",
    "constituicao de sociedade": "Company Incorporation",
    "contrato de sociedade": "Articles of Association",
    "alteracao ao contrato de sociedade": "Amendment to Articles of Association",
    "alteracao do contrato de sociedade": "Amendment to Articles of Association",
    "aumento de capital": "Capital Increase",
    "reducao de capital": "Capital Reduction",
    "mudanca de sede": "Change of Registered Office",
    "designacao de membros de orgaos sociais": "Appointment of Corporate Officers",
    "cessacao de funcoes de membros de orgaos sociais": "Resignation/Removal of Corporate Officers",
    "dissolucao e encerramento da liquidacao": "Dissolution and Closure of Liquidation",
    "dissolucao": "Dissolution",
    "encerramento da liquidacao": "Closure of Liquidation",
    "projeto de fusao": "Merger Plan",
    "projecto de fusao": "Merger Plan",
    "fusao": "Merger",
    "projeto de cisao": "Demerger Plan",
    "projecto de cisao": "Demerger Plan",
    "cisao": "Demerger",
    "transformacao": "Conversion (Change of Legal Form)",
    "constituicao de associacao/fundacao": "Incorporation of Association/Foundation",
    "extincao de associacao/fundacao": "Dissolution of Association/Foundation",
    "outros": "Other",
}

GLOSSARY = {"legal_nature": LEGAL_NATURE, "publication_type": PUBLICATION_TYPE}


def load(path: Path) -> tuple[list[dict], list[str]]:
    if path.suffix.lower() == ".json":
        records = json.loads(path.read_text(encoding="utf-8"))
        fields = list(records[0].keys()) if records else []
        return records, fields
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        return list(reader), list(reader.fieldnames or [])


def save(path: Path, records: list[dict], fields: list[str]) -> None:
    if path.suffix.lower() == ".json":
        path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
        return
    # utf-8-sig so Excel shows the accents in the (untranslated) names correctly
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(records)


def translate_content(records: list[dict]) -> None:
    try:
        from deep_translator import GoogleTranslator
    except ImportError:
        sys.exit("--content needs: pip install deep-translator")
    tr = GoogleTranslator(source="pt", target="en")
    cache: dict[str, str] = {}
    for r in records:
        text = (r.get("publication_content") or "").strip()
        if not text:
            continue
        if text not in cache:
            # Google Translate takes at most ~5000 characters per request
            parts = [text[i:i + 4500] for i in range(0, len(text), 4500)]
            cache[text] = " ".join(tr.translate(p) or "" for p in parts)
        r["publication_content"] = cache[text]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", type=Path, help="output/publications_*.csv or .json")
    ap.add_argument("--content", action="store_true",
                    help="also translate publication_content (sends that text to Google Translate)")
    a = ap.parse_args()

    records, fields = load(a.file)
    unknown: dict[str, set[str]] = {}
    for r in records:
        for col, table in GLOSSARY.items():
            value = r.get(col)
            if not value:
                continue
            en = table.get(key(value))
            if en:
                r[col] = en
            else:
                unknown.setdefault(col, set()).add(value)
    if a.content:
        translate_content(records)

    out = a.file.with_name(f"{a.file.stem}_en{a.file.suffix}")
    save(out, records, fields)
    print(f"{len(records)} record(s) -> {out}")
    for col, values in unknown.items():
        print(f"not in glossary, kept in Portuguese ({col}): " + "; ".join(sorted(values)))


if __name__ == "__main__":
    main()
