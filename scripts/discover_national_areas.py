#!/usr/bin/env python3
"""Discover the public Älgdata area selector nationally.

This is a read-only catalogue crawl. It enumerates county, AFO and area
selector options for both current and historical boundary modes. It does not
assume that a portal area ID is a permanent geographic identity.
"""
from __future__ import annotations
import argparse, asyncio, csv, json, re
from datetime import datetime, timezone
from pathlib import Path

URL = "https://algdata-apps.lansstyrelsen.se/algdata-apps-stat/"

# Sweden has 21 counties, but Gotland is not part of the operational county
# coverage in the Älgdata statistics selector. Keep it explicit as a
# non-applicable county rather than reporting it as a discovery gap.
SWEDISH_COUNTIES = [
    "Blekinge län", "Dalarnas län", "Gotlands län", "Gävleborgs län",
    "Hallands län", "Jämtlands län", "Jönköpings län", "Kalmar län",
    "Kronobergs län", "Norrbottens län", "Skåne län", "Stockholms län",
    "Södermanlands län", "Uppsala län", "Värmlands län",
    "Västerbottens län", "Västernorrlands län", "Västmanlands län",
    "Västra Götalands län", "Örebro län", "Östergötlands län",
]
NON_APPLICABLE_COUNTIES = {
    "Gotlands län": "Ingår inte i Älgdatas länsväljare; enligt verksamhetsuppgiften finns ingen älgstam/älgförvaltning på Gotland."
}
EXPECTED_SWEDISH_COUNTIES = [
    county for county in SWEDISH_COUNTIES
    if county not in NON_APPLICABLE_COUNTIES
]


def county_discovery_audit(seen_counties):
    seen = {str(x).strip() for x in seen_counties}
    expected = set(EXPECTED_SWEDISH_COUNTIES)
    excluded = [
        {"county": county, "reason": reason}
        for county, reason in sorted(NON_APPLICABLE_COUNTIES.items())
    ]
    return {
        "administrative_county_count": len(SWEDISH_COUNTIES),
        "expected_county_count": len(EXPECTED_SWEDISH_COUNTIES),
        "seen_county_count": len(seen),
        "seen_counties": sorted(seen),
        "missing_expected_counties": sorted(expected - seen),
        "unexpected_counties": sorted(seen - set(SWEDISH_COUNTIES)),
        "non_applicable_counties": excluded,
        "complete": expected.issubset(seen),
    }

async def options(select):
    return await select.locator("option").evaluate_all(
        "(els) => els.map(o => ({label:o.text.trim(), value:o.value, disabled:o.disabled}))"
    )

async def choose_report(select, report_id):
    for o in await options(select):
        try:
            cfg = json.loads(o["value"])
        except Exception:
            continue
        if str(cfg.get("Id")) == str(report_id):
            await select.select_option(value=o["value"])
            return
    raise RuntimeError(f"Report Id={report_id} unavailable")

def latest_year_window(starts, ends):
    """Choose the newest enabled start season and its newest enabled end season."""
    valid_starts = [x for x in starts if x.get("value") and not x.get("disabled")]
    valid_ends = [x for x in ends if x.get("value") and not x.get("disabled")]
    if not valid_starts or not valid_ends:
        raise ValueError("No enabled hunting-year options")
    return valid_starts[-1], valid_ends[-1]


def exact_season_option(choices, season):
    """Select exactly one enabled label with an unambiguous nonempty value."""
    matches = [o for o in choices if o.get("label") == season]
    if len(matches) != 1 or matches[0].get("disabled") or not matches[0].get("value"):
        raise ValueError(f"Exact season {season!r} is unavailable or ambiguous")
    choice = matches[0]
    if sum(o.get("value") == choice["value"] for o in choices) != 1:
        raise ValueError(f"Exact season {season!r} has an ambiguous option value")
    return choice


async def require_selected_option(select, choice):
    """Check the actual selected label/value, not merely select_option's return."""
    selected = await select.locator("option:checked").evaluate_all(
        "(els) => els.map(o => ({label:o.text.trim(), value:o.value, disabled:o.disabled}))"
    )
    if selected != [{"label": choice["label"], "value": choice["value"], "disabled": False}]:
        raise ValueError(f"Selector readback differs from requested option {choice['label']!r}")


async def select_exact_window(page, from_select, to_select, season):
    start = exact_season_option(await options(from_select), season)
    await from_select.select_option(value=start["value"])
    await page.wait_for_timeout(250)
    end = exact_season_option(await options(to_select), season)
    await to_select.select_option(value=end["value"])
    await page.wait_for_timeout(450)
    await require_selected_option(from_select, start)
    await require_selected_option(to_select, end)
    return start, end


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path("data/national_area_catalog"))
    ap.add_argument("--report-id", default="4")
    ap.add_argument("--county", action="append", help="Optional county label filter; repeatable")
    ap.add_argument("--exact-season", help="Require this exact start and end season for each observation; no fallback")
    args = ap.parse_args()
    if args.exact_season:
        match = re.fullmatch(r"(\d{4})/(\d{4})", args.exact_season)
        if not match or int(match[2]) != int(match[1]) + 1:
            ap.error("--exact-season must be a consecutive YYYY/YYYY hunting season")
    args.out.mkdir(parents=True, exist_ok=True)
    rows, errors, coverage = [], [], []
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page(viewport={"width": 1440, "height": 1000})
        page.set_default_timeout(20000)
        await page.goto(URL, wait_until="domcontentloaded", timeout=60000)
        selects = page.locator("select")
        await selects.nth(5).wait_for(state="attached", timeout=30000)
        await choose_report(selects.nth(0), args.report_id)
        counties = await options(selects.nth(1))
        counties = [c for c in counties if c["value"] not in ("", "-1") and c["label"]]
        if args.county:
            wanted = {x.casefold() for x in args.county}
            counties = [c for c in counties if c["label"].casefold() in wanted]
        for county in counties:
            try:
                await selects.nth(1).select_option(value=county["value"])
                await page.wait_for_timeout(500)
                for mode, radio_value in (("current", "G"), ("historical", "F")):
                    try:
                        radio = page.locator(f'input[name="optTypeAFO"][value="{radio_value}"]')
                        if await radio.count():
                            await radio.check()
                            await page.wait_for_timeout(300)
                        afos = [x for x in await options(selects.nth(2)) if x["value"] not in ("", "-1") and x["label"]]
                        for afo in afos:
                            try:
                                await selects.nth(2).select_option(value=afo["value"])
                                await page.wait_for_timeout(350)
                                if args.exact_season:
                                    start_choice, end_choice = await select_exact_window(
                                        page, selects.nth(3), selects.nth(4), args.exact_season
                                    )
                                else:
                                    starts = [x for x in await options(selects.nth(3)) if not x["disabled"] and x["value"]]
                                    if not starts:
                                        raise RuntimeError("No enabled start-year options")
                                    await selects.nth(3).select_option(value=starts[-1]["value"])
                                    await page.wait_for_timeout(250)
                                    ends = [x for x in await options(selects.nth(4)) if not x["disabled"] and x["value"]]
                                    start_choice, end_choice = latest_year_window(starts, ends)
                                    await selects.nth(4).select_option(value=end_choice["value"])
                                    await page.wait_for_timeout(450)
                                areas = [x for x in await options(selects.nth(5)) if x["value"] not in ("", "-1") and x["label"]]
                                coverage.append({"county":county["label"],"afo":afo["label"],"afo_id":afo["value"],"boundary_mode":mode,
                                                 "from_year":start_choice["label"],"to_year":end_choice["label"],"area_count":len(areas)})
                                for area in areas:
                                    label = area["label"]
                                    match = re.match(r"^\s*([^\s]+)\s*[-–]\s*(.*?)\s*$", label)
                                    rows.append({
                                        "county":county["label"], "county_portal_value":county["value"],
                                        "afo_name":afo["label"], "afo_portal_value":afo["value"],
                                        "boundary_mode":mode, "from_year":start_choice["label"], "to_year":end_choice["label"],
                                        "area_portal_id":area["value"], "area_display_id":match.group(1) if match else "",
                                        "area_name":match.group(2) if match else label,
                                        "area_label_raw":label, "catalogued_at_utc":datetime.now(timezone.utc).isoformat(),
                                    })
                            except Exception as exc:
                                errors.append({"county":county["label"],"afo":afo["label"],"mode":mode,"error":str(exc)[:500]})
                    except Exception as exc:
                        errors.append({"county":county["label"],"mode":mode,"error":str(exc)[:500]})
            except Exception as exc:
                errors.append({"county":county["label"],"error":str(exc)[:500]})
        await browser.close()
    csv_path = args.out / "national_area_catalog.csv"
    fields = list(rows[0]) if rows else ["county","afo_name","boundary_mode","area_portal_id","area_name"]
    with csv_path.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields,delimiter=";"); w.writeheader(); w.writerows(rows)
    county_audit = county_discovery_audit([c["label"] for c in counties]) if not args.county else {
        "scope": "filtered",
        "administrative_county_count": len(SWEDISH_COUNTIES),
        "expected_county_count": len(EXPECTED_SWEDISH_COUNTIES),
        "seen_county_count": len(counties),
        "seen_counties": [c["label"] for c in counties],
        "missing_expected_counties": [],
        "unexpected_counties": [],
        "non_applicable_counties": [
            {"county": county, "reason": reason}
            for county, reason in sorted(NON_APPLICABLE_COUNTIES.items())
        ],
        "complete": None,
    }
    report = {"catalogued_at_utc":datetime.now(timezone.utc).isoformat(),"source_url":URL,
              "report_id":args.report_id,"exact_season_requested":args.exact_season,"area_observations":len(rows),"unique_portal_area_ids":len({r["area_portal_id"] for r in rows}),
              "counties_seen":len(counties),"county_audit":county_audit,"county_afo_coverage":coverage,"errors":errors,
              "interpretation":"Selector catalogue only. IDs and labels are observations, not verified stable geographic identities; current/historical modes and year coverage must be retained."}
    (args.out/"national_area_catalog.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"csv":str(csv_path),"area_observations":len(rows),"unique_portal_area_ids":report["unique_portal_area_ids"],
                      "counties":len(counties),"missing_expected_counties":county_audit["missing_expected_counties"],
                      "non_applicable_counties":county_audit["non_applicable_counties"],
                      "afo_combinations":len(coverage),"errors":len(errors)},ensure_ascii=False,indent=2))
    if not rows: raise SystemExit("No area options discovered")

if __name__ == "__main__":
    asyncio.run(main())
