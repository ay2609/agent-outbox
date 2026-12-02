"""SEC EDGAR Form D: daily form index -> primary_doc.xml per filing.

Form D is filed within 15 days of the first sale of a private offering, so it is often the
earliest public trace of a US round. We keep operating companies and drop pooled funds,
real estate and other non-startup issuers.
"""
import re
import xml.etree.ElementTree as ET
from datetime import date, timedelta

from .. import http

SKIP_INDUSTRY = {
    "Pooled Investment Fund", "REITS and Finance", "Residential", "Commercial", "Other Real Estate",
    "Construction", "Lodging and Conventions", "Restaurants", "Insurance", "Investing", "Commercial Banking",
    "Investment Banking", "Other Banking and Financial Services", "Oil and Gas", "Coal Mining", "Agriculture",
    "Tourism and Travel Services", "Airlines and Airports", "Retailing",
}


def _index_url(d):
    q = (d.month - 1) // 3 + 1
    return f"https://www.sec.gov/Archives/edgar/daily-index/{d.year}/QTR{q}/form.{d:%Y%m%d}.idx"


def _filings_for_day(d):
    try:
        text = http.get(_index_url(d))
    except Exception as e:  # noqa: BLE001  (404 on weekends/holidays)
        if "404" in str(e) or "403" in str(e):
            return []
        raise
    out = []
    for line in text.splitlines():
        if not (line.startswith("D ") or line.startswith("D/A ")):
            continue
        parts = re.split(r"\s{2,}", line.strip())
        if len(parts) < 5:
            continue
        form, company, cik, filed, path = parts[0], parts[1], parts[2], parts[3], parts[-1]
        acc = path.rsplit("/", 1)[-1].replace(".txt", "")
        out.append({"form": form, "company": company, "cik": cik, "filed": filed, "accession": acc})
    return out


def _txt(el, path):
    x = el.find(path)
    return x.text.strip() if x is not None and x.text else None


def parse_primary_doc(xml_text):
    root = ET.fromstring(xml_text)
    # strip namespaces
    for el in root.iter():
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
    iss = root.find("primaryIssuer")
    off = root.find("offeringData")
    people = []
    for rp in root.iter("relatedPersonInfo"):
        nm = " ".join(filter(None, [_txt(rp, "relatedPersonName/firstName"), _txt(rp, "relatedPersonName/lastName")]))
        rels = [r.text for r in rp.iter("relationship") if r.text]
        if nm:
            people.append({"name": nm, "roles": rels})

    def num(p):
        v = _txt(off, p) if off is not None else None
        try:
            return float(v) if v not in (None, "Indefinite") else None
        except ValueError:
            return None

    return {
        "issuer": _txt(iss, "entityName") if iss is not None else None,
        "entity_type": _txt(iss, "entityType") if iss is not None else None,
        "year_of_inc": _txt(iss, "yearOfInc/value") if iss is not None else None,
        "state": _txt(iss, "issuerAddress/stateOrCountry") if iss is not None else None,
        "city": _txt(iss, "issuerAddress/city") if iss is not None else None,
        "industry": _txt(off, "industryGroup/industryGroupType") if off is not None else None,
        "fund_type": _txt(off, "industryGroup/investmentFundInfo/investmentFundType") if off is not None else None,
        "is_amendment": (_txt(off, "typeOfFiling/newOrAmendment/isAmendment") or "").lower() == "true" if off is not None else False,
        "first_sale": _txt(off, "typeOfFiling/dateOfFirstSale/value") if off is not None else None,
        "securities": [t.tag for t in (off.find("typesOfSecuritiesOffered") if off is not None and off.find("typesOfSecuritiesOffered") is not None else []) if (t.text or "").lower() == "true"],
        "total_offering": num("offeringSalesAmounts/totalOfferingAmount"),
        "total_sold": num("offeringSalesAmounts/totalAmountSold"),
        "investors": num("investors/totalNumberAlreadyInvested"),
        "people": people[:8],
    }


def fetch(cfg, since_days=2):
    """Yield raw items for Form D filings filed in the last `since_days` days."""
    today = date.today()
    max_per_day = int(cfg.get("max_filings_per_day", 400))
    for back in range(since_days, -1, -1):
        d = today - timedelta(days=back)
        for f in _filings_for_day(d)[:max_per_day]:
            cik = f["cik"].lstrip("0")
            acc_nodash = f["accession"].replace("-", "")
            url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc_nodash}/primary_doc.xml"
            try:
                info = parse_primary_doc(http.get(url))
            except Exception:  # noqa: BLE001
                continue
            if info["fund_type"] or (info["industry"] in SKIP_INDUSTRY):
                continue
            if info["entity_type"] and "Corporation" not in info["entity_type"] and "Limited Liability" not in info["entity_type"]:
                continue
            title = f"Form {f['form']}: {info['issuer'] or f['company']} reports ${info['total_sold'] or 0:,.0f} sold ({info['industry'] or 'n/a'})"
            yield {
                "source": "edgar_formd",
                "external_id": f["accession"],
                "url": f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc_nodash}/",
                "title": title,
                "body": f"Industry: {info['industry']}. {info['city']}, {info['state']}. Incorporated {info['year_of_inc']}. "
                        f"Securities: {', '.join(info['securities'])}. Investors: {info['investors']}. "
                        f"People: {', '.join(p['name'] for p in info['people'])}.",
                "published_at": f["filed"][:4] + "-" + f["filed"][4:6] + "-" + f["filed"][6:8] if len(f["filed"]) == 8 else f["filed"],
                "extra": info,
            }
