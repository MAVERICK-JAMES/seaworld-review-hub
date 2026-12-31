#!/usr/bin/env python3
"""
SEAWORLD 신사업 통합관리 — 일일 자동 동기화 브리지 (sync_from_source.py)

기존 공개 피드(market / cases)를 내려받아 schema.sql 형식에 맞게 변환한 뒤,
Supabase REST API(POST /rest/v1/<table>?on_conflict=external_key)로 upsert 합니다.
external_key 기준 merge-duplicates 처리로 재실행 시 중복이 발생하지 않습니다.

필수 환경변수 (실제 업로드 시):
  - SUPABASE_URL               (예: https://YOUR_PROJECT_REF.supabase.co)
  - SUPABASE_SERVICE_ROLE_KEY  (GitHub Secrets 에 저장, 절대 코드/프론트에 노출 금지)

선택 실행 옵션:
  --dry-run   실제 Supabase 업로드 없이 공개 피드 조회·변환·검증만 수행
"""

import argparse
import gzip
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List

SOURCE_BASE = os.environ.get(
    "SEAWORLD_SOURCE_BASE",
    "https://seaworld-review-hub.edgedattic3.chatgpt.site",
).rstrip("/")

USER_AGENT = "Mozilla/5.0 (compatible; Google-Agent; +https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"

ALL_SECTORS = ["ferry", "auto", "ip", "travel", "ma", "cases"]

TOPIC_TO_SECTOR = {
    "국제카페리": "ferry",
    "국제물류": "ferry",
    "자동차 PDI": "auto",
    "전기차 A/S": "auto",
    "전문운송": "auto",
    "IP 유통사업": "ip",
    "호텔": "travel",
    "여행업": "travel",
    "비연관 M&A": "ma",
    "MRO": "cases",
    "기숙사": "cases",
    "환경·자원": "cases",
    "산업·소재": "cases",
    "확장서비스": "cases",
}

FIELD_TO_SECTOR = {
    "해운·물류·모빌리티": "ferry",
    "여행사업": "travel",
    "생활·관광·소비재": "cases",
    "산업·에너지·환경": "cases",
    "기업서비스·금융·유통": "cases",
    "IT·통신·디지털": "cases",
    "식음료": "cases",
    "창업투자": "ma",
}


def fetch_json_with_retry(url: str, retries: int = 4, timeout: int = 45) -> List[Dict[str, Any]]:
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
                "Accept-Encoding": "gzip",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                enc = (resp.headers.get("Content-Encoding") or "").lower()
                if "gzip" in enc:
                    raw = gzip.decompress(raw)
                data = json.loads(raw.decode("utf-8"))
                if not isinstance(data, list):
                    raise ValueError(f"예상치 못한 응답 형식 (list 아님): {type(data).__name__}")
                return data
        except Exception as exc:
            last_err = exc
            print(f"[WARN] {url} 조회 실패 (시도 {attempt}/{retries}): {exc}", file=sys.stderr)
            if attempt < retries:
                time.sleep(2 * attempt)
    raise RuntimeError(f"피드 조회 최종 실패: {url} ({last_err})")


def transform_market_reports(raw_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for r in raw_items:
        ext_key = (r.get("id") or "").strip()
        title = (r.get("title") or "").strip()
        pub_date = (r.get("date") or "").strip()
        if not ext_key or not title or not pub_date:
            continue

        topic = (r.get("topic") or "").strip() or "주간 종합"
        if topic == "주간 종합":
            sector_id = None
            linked = ALL_SECTORS
        else:
            sector_id = TOPIC_TO_SECTOR.get(topic)
            linked = [sector_id] if sector_id else []

        raw_sources = r.get("sources") or []
        norm_sources = [
            {
                "label": (s.get("title") or s.get("label") or "").strip(),
                "url": (s.get("url") or "").strip(),
            }
            for s in raw_sources
            if isinstance(s, dict)
        ]

        cutoff = (r.get("cutoff") or "").strip()
        pub_time = f"{cutoff} KST" if cutoff else ""
        summary = (r.get("summary") or "").strip()
        body = (r.get("body") or r.get("publicResults") or "").strip()

        records.append({
            "external_key": ext_key,
            "sector_id": sector_id,
            "linked_sector_ids": linked,
            "sub_category": topic,
            "title": title,
            "visibility_badge": "개요 공개",
            "summary": summary or None,
            "body": body or None,
            "sources": norm_sources,
            "published_at": pub_date,
            "published_time_kst": pub_time or None,
        })
    return records


def transform_cases(raw_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for c in raw_items:
        ext_key = (c.get("id") or "").strip()
        company_name = (c.get("name") or "").strip()
        if not ext_key or not company_name:
            continue

        field = (c.get("field") or "").strip()
        sector_id = FIELD_TO_SECTOR.get(field, "cases")
        headline = (c.get("headline") or "").strip()
        list_summary = f"{field} · {headline}" if (field and headline) else (headline or field)

        raw_updates = c.get("updates") or []
        timeline = [
            {
                "date": (u.get("date") or "").strip(),
                "headline": (u.get("headline") or "").strip(),
                "note": (u.get("event") or u.get("metric") or "").strip(),
            }
            for u in raw_updates
            if isinstance(u, dict)
        ]

        latest_date = (c.get("date") or "").strip()
        if not latest_date:
            upd_dates = [u["date"] for u in timeline if re.match(r"^\d{4}-\d{2}-\d{2}$", u["date"])]
            latest_date = max(upd_dates) if upd_dates else None
        else:
            latest_date = latest_date if re.match(r"^\d{4}-\d{2}-\d{2}$", latest_date) else None

        raw_sources = c.get("sources") or []
        norm_sources = [
            {
                "label": (s.get("title") or s.get("label") or "").strip(),
                "url": (s.get("url") or "").strip(),
            }
            for s in raw_sources
            if isinstance(s, dict)
        ]

        records.append({
            "external_key": ext_key,
            "company_name": company_name,
            "case_category": (c.get("kind") or "다각화 사례").strip(),
            "sector_group": field or None,
            "sector_id": sector_id,
            "industry": (c.get("industry") or "").strip() or None,
            "list_summary": list_summary or None,
            "company_overview": (c.get("summary") or "").strip() or None,
            "public_performance": (c.get("numbers") or "").strip() or None,
            "body": (c.get("metric") or "").strip() or None,
            "timeline": timeline,
            "sources": norm_sources,
            "latest_date": latest_date,
        })
    return records


def supabase_upsert(
    supabase_url: str,
    service_key: str,
    table: str,
    records: List[Dict[str, Any]],
    chunk_size: int = 100,
) -> int:
    endpoint = f"{supabase_url.rstrip('/')}/rest/v1/{table}?on_conflict=external_key"
    headers = {
        "User-Agent": USER_AGENT,
        "apikey": service_key,
        "Authorization": f"Bearer {service_key}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }

    sent = 0
    for i in range(0, len(records), chunk_size):
        batch = records[i : i + chunk_size]
        payload = json.dumps(batch, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(endpoint, data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                if resp.status not in (200, 201, 204):
                    raise RuntimeError(f"예상치 못한 HTTP 상태 {resp.status}")
                sent += len(batch)
                print(f"[UPSERT] {table} 배치 {i // chunk_size + 1}: HTTP {resp.status} ({len(batch)}건)")
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"[ERROR] {table} upsert 실패 HTTP {e.code}: {err_body}") from e
    return sent


def main() -> int:
    parser = argparse.ArgumentParser(description="SEAWORLD 공개 피드 -> Supabase 일일 동기화")
    parser.add_argument("--dry-run", action="store_true", help="업로드 없이 조회·변환만 검증")
    args = parser.parse_args()

    print(f"=== SEAWORLD 일일 동기화 시작 (source={SOURCE_BASE}) ===")

    raw_market = fetch_json_with_retry(f"{SOURCE_BASE}/api/public-hub?feed=market")
    raw_cases = fetch_json_with_retry(f"{SOURCE_BASE}/api/public-hub?feed=cases")
    print(f"[FETCH] market={len(raw_market)}건, cases={len(raw_cases)}건")

    mr_records = transform_market_reports(raw_market)
    dc_records = transform_cases(raw_cases)
    empty_case_dates = sum(1 for r in dc_records if r["latest_date"] is None)
    print(
        f"[TRANSFORM] market_reports={len(mr_records)}건, "
        f"diversification_cases={len(dc_records)}건 (latest_date NULL={empty_case_dates}건)"
    )

    if args.dry_run:
        print("[DRY-RUN] 검증 완료 (Supabase 업로드 생략)")
        return 0

    supabase_url = os.environ.get("SUPABASE_URL", "").strip()
    service_key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not supabase_url or not service_key:
        print("[ERROR] SUPABASE_URL 및 SUPABASE_SERVICE_ROLE_KEY 환경변수가 필요합니다.", file=sys.stderr)
        return 1

    mr_sent = supabase_upsert(supabase_url, service_key, "market_reports", mr_records, chunk_size=100)
    dc_sent = supabase_upsert(supabase_url, service_key, "diversification_cases", dc_records, chunk_size=50)

    print(f"=== 동기화 완료: market_reports {mr_sent}건, diversification_cases {dc_sent}건 upsert ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
