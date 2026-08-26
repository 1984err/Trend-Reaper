from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCHEMA = """
CREATE TABLE IF NOT EXISTS research_reviews(
 id INTEGER PRIMARY KEY, generated_at TEXT NOT NULL, evidence_generated_at TEXT,
 evidence_hash TEXT NOT NULL, regime TEXT, matured_candidates INTEGER NOT NULL DEFAULT 0,
 blocker_fingerprint TEXT, report TEXT NOT NULL, metadata_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_research_reviews_generated ON research_reviews(generated_at DESC);
CREATE TABLE IF NOT EXISTS research_recommendations(
 id INTEGER PRIMARY KEY, review_id INTEGER NOT NULL, created_at TEXT NOT NULL,
 title TEXT NOT NULL, hypothesis TEXT NOT NULL, test TEXT NOT NULL,
 falsifier TEXT NOT NULL, rationale TEXT, linked_candidate_id TEXT,
 linked_candidate_ids_json TEXT, minimum_matured INTEGER,
 priority TEXT NOT NULL DEFAULT 'medium', decision TEXT NOT NULL DEFAULT 'hold',
 status TEXT NOT NULL DEFAULT 'proposed', outcome_json TEXT,
 updated_at TEXT NOT NULL, FOREIGN KEY(review_id) REFERENCES research_reviews(id)
);
CREATE INDEX IF NOT EXISTS idx_research_recommendations_status ON research_recommendations(status,decision);
CREATE TABLE IF NOT EXISTS research_lessons(
 id INTEGER PRIMARY KEY, recommendation_id INTEGER UNIQUE, created_at TEXT NOT NULL,
 conclusion TEXT NOT NULL, evidence_json TEXT NOT NULL,
 FOREIGN KEY(recommendation_id) REFERENCES research_recommendations(id)
);
"""


def _connect(path: str | Path) -> sqlite3.Connection:
    connection=sqlite3.connect(path); connection.row_factory=sqlite3.Row
    connection.executescript(SCHEMA)
    columns={row[1] for row in connection.execute("PRAGMA table_info(research_recommendations)")}
    if "linked_candidate_ids_json" not in columns:
        connection.execute("ALTER TABLE research_recommendations ADD COLUMN linked_candidate_ids_json TEXT")
    if "minimum_matured" not in columns:
        connection.execute("ALTER TABLE research_recommendations ADD COLUMN minimum_matured INTEGER")
    connection.execute("PRAGMA optimize")
    return connection


def _fingerprint_blockers(trend: dict[str,Any]) -> str:
    titles=sorted(str(x.get("title")) for x in trend.get("research",{}).get("blockers",[]))
    return hashlib.sha256("|".join(titles).encode()).hexdigest()[:16]


def _candidate_map(trend: dict[str,Any]) -> dict[str,dict[str,Any]]:
    return {item["id"]:item for item in trend.get("outlook",{}).get("candidatePatterns",[])}


def _unique_matured_episodes(trend: dict[str,Any]) -> int:
    outlook=trend.get("outlook",{})
    horizon_ledger=outlook.get("prospective") or []
    if horizon_ledger:
        # Horizons overlap each other, so adding 12h, 24h, and 48h outcomes
        # would still multiply the same market interval. The largest frozen,
        # non-overlapping horizon count is the conservative independent total.
        return max((int(item.get("matured") or 0) for item in horizon_ledger),default=0)
    candidates=outlook.get("candidatePatterns",[])
    timestamps={
        str(timestamp)
        for item in candidates
        for timestamp in ((item.get("prospective") or {}).get("maturedEpisodeTimes") or [])
        if timestamp
    }
    if timestamps:
        return len(timestamps)
    # Older payloads do not contain episode timestamps. The largest individual
    # count is conservative; summing would count one shared event repeatedly.
    return max((int((item.get("prospective") or {}).get("matured") or 0) for item in candidates),default=0)


def refresh_outcomes(path: str | Path, trend: dict[str,Any]) -> None:
    connection=_connect(path); candidates=_candidate_map(trend); now=datetime.now(timezone.utc).isoformat()
    recommendations=connection.execute("SELECT * FROM research_recommendations WHERE decision='accept' AND status IN ('approved','collecting','promising')").fetchall()
    for row in recommendations:
        linked_ids=json.loads(row["linked_candidate_ids_json"]) if row["linked_candidate_ids_json"] else ([row["linked_candidate_id"]] if row["linked_candidate_id"] else [])
        linked=[candidates[item] for item in linked_ids if item in candidates]
        if not linked:
            continue
        members=[]
        for candidate in linked:
            prospective=candidate.get("prospective") or {}
            members.append({"candidateId":candidate["id"],"matured":int(prospective.get("matured") or 0),"pending":int(prospective.get("pending") or 0),"hitRate":prospective.get("hitRate"),"averageReturn":prospective.get("averageReturn"),"positiveRateLift":prospective.get("positiveRateLift"),"candidateStatus":candidate.get("status")})
        matured=min(item["matured"] for item in members); minimum=int(row["minimum_matured"] or 20)
        complete=matured>=minimum
        passed=complete and all(item["hitRate"] is not None and item["averageReturn"] is not None and item["averageReturn"]>0 and (item["positiveRateLift"] is None or item["positiveRateLift"]>0) for item in members)
        status="collecting"
        if complete: status="supported" if passed else "rejected"
        elif matured>=max(3,minimum//2) and all(item["averageReturn"] is not None and item["averageReturn"]>0 for item in members): status="promising"
        outcome={"candidateIds":linked_ids,"members":members,"matured":matured,"minimumMatured":minimum,"pending":sum(item["pending"] for item in members),"hitRate":min((item["hitRate"] for item in members if item["hitRate"] is not None),default=None),"averageReturn":min((item["averageReturn"] for item in members if item["averageReturn"] is not None),default=None)}
        connection.execute("UPDATE research_recommendations SET status=?,outcome_json=?,updated_at=? WHERE id=?",(status,json.dumps(outcome,separators=(",",":")),now,row["id"]))
        if status in {"supported","rejected"}:
            conclusion=f"{row['title']} was {status} after {matured} clean prospective episodes."
            connection.execute("INSERT OR IGNORE INTO research_lessons(recommendation_id,created_at,conclusion,evidence_json) VALUES(?,?,?,?)",(row["id"],now,conclusion,json.dumps(outcome,separators=(",",":"))))
    connection.commit(); connection.close()


def save_review(path: str | Path, *, evidence: dict[str,Any], report: str, memory: dict[str,Any] | None) -> dict[str,Any]:
    connection=_connect(path); generated=datetime.now(timezone.utc).isoformat(); trend=evidence.get("currentRegime") or {}; research=evidence.get("researchStatus") or {}
    encoded=json.dumps(evidence,separators=(",",":"),sort_keys=True,allow_nan=False); digest=hashlib.sha256(encoded.encode()).hexdigest()
    matured=_unique_matured_episodes({"outlook":research.get("outlook") or {}})
    blockers=hashlib.sha256("|".join(sorted(str(x.get("title")) for x in research.get("blockers",[]))).encode()).hexdigest()[:16]
    cursor=connection.execute("INSERT INTO research_reviews(generated_at,evidence_generated_at,evidence_hash,regime,matured_candidates,blocker_fingerprint,report,metadata_json) VALUES(?,?,?,?,?,?,?,?)",(generated,evidence.get("dashboardGeneratedAt"),digest,(trend.get("latest") or {}).get("state"),matured,blockers,report,json.dumps({"packetSchema":evidence.get("packetSchema"),"charterVersion":(evidence.get("researchCharter") or {}).get("version"),"charterHash":(evidence.get("researchCharter") or {}).get("sha256")},separators=(",",":"))))
    review_id=int(cursor.lastrowid); saved=0
    valid_candidate_ids=set(_candidate_map({"outlook":research.get("outlook") or {}}))
    for item in (memory or {}).get("recommendations",[])[:3]:
        required=("title","hypothesis","test","falsifier")
        if not isinstance(item,dict) or any(not str(item.get(key,"")).strip() for key in required): continue
        linked_ids=[str(value)[:200] for value in (item.get("linkedCandidateIds") or []) if str(value).strip()][:8]
        single=str(item.get("linkedCandidateId") or "")[:200] or None
        if single and single not in linked_ids: linked_ids.insert(0,single)
        if any(candidate_id not in valid_candidate_ids for candidate_id in linked_ids):
            # A malformed model-produced ID must never bind a deterministic
            # outcome tracker. Preserve the proposal as an unlinked method test.
            linked_ids=[]; single=None
        minimum=int(item.get("minimumMatured") or 20)
        connection.execute("INSERT INTO research_recommendations(review_id,created_at,title,hypothesis,test,falsifier,rationale,linked_candidate_id,linked_candidate_ids_json,minimum_matured,priority,decision,status,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,'hold','proposed',?)",(review_id,generated,str(item["title"])[:160],str(item["hypothesis"])[:1000],str(item["test"])[:1200],str(item["falsifier"])[:1000],str(item.get("rationale") or "")[:1000],single,json.dumps(linked_ids,separators=(",",":")) if linked_ids else None,max(1,min(minimum,1000)),str(item.get("priority") or "medium")[:20],generated)); saved+=1
    connection.commit(); connection.close()
    return {"reviewId":review_id,"recommendationsSaved":saved}


def set_decision(path: str | Path, recommendation_id: int, decision: str) -> dict[str,Any]:
    if decision not in {"accept","hold","reject"}: raise ValueError("invalid_decision")
    connection=_connect(path); row=connection.execute("SELECT id FROM research_recommendations WHERE id=?",(recommendation_id,)).fetchone()
    if not row: connection.close(); raise KeyError("not_found")
    status={"accept":"approved","hold":"proposed","reject":"dismissed"}[decision]
    connection.execute("UPDATE research_recommendations SET decision=?,status=?,updated_at=? WHERE id=?",(decision,status,datetime.now(timezone.utc).isoformat(),recommendation_id)); connection.commit(); connection.close()
    return {"id":recommendation_id,"decision":decision,"status":status}


def memory_summary(path: str | Path, trend: dict[str,Any] | None = None) -> dict[str,Any]:
    if trend is not None: refresh_outcomes(path,trend)
    connection=_connect(path)
    reviews=[dict(row) for row in connection.execute("SELECT id,generated_at,evidence_generated_at,regime,matured_candidates,report FROM research_reviews ORDER BY id DESC LIMIT 10")]
    recommendations=[]
    for row in connection.execute("SELECT * FROM research_recommendations ORDER BY id DESC LIMIT 30"):
        item=dict(row); item["outcome"]=json.loads(item.pop("outcome_json")) if item.get("outcome_json") else None; recommendations.append(item)
    lessons=[dict(row) for row in connection.execute("SELECT * FROM research_lessons ORDER BY id DESC LIMIT 20")]
    connection.close()
    worthwhile=True; reasons=[]
    if reviews and trend is not None:
        latest=reviews[0]; now=datetime.now(timezone.utc); last=datetime.fromisoformat(latest["generated_at"])
        current_matured=_unique_matured_episodes(trend)
        current_regime=(trend.get("latest") or {}).get("state")
        current_blockers=_fingerprint_blockers(trend)
        connection=_connect(path); full=connection.execute("SELECT blocker_fingerprint FROM research_reviews WHERE id=?",(latest["id"],)).fetchone(); connection.close()
        if (now-last).total_seconds()>=7*86400: reasons.append("Seven days have passed since the last review")
        if current_matured-int(latest["matured_candidates"] or 0)>=5: reasons.append("At least five new independent episodes matured")
        if current_regime!=latest["regime"]: reasons.append(f"Regime changed from {latest['regime']} to {current_regime}")
        if full and current_blockers!=full["blocker_fingerprint"]: reasons.append("Research blockers changed")
        worthwhile=bool(reasons)
    elif not reviews: reasons=["No research-method review has been saved yet"]
    return {"reviewWorthwhile":worthwhile,"reviewReasons":reasons,"reviews":reviews,"recommendations":recommendations,"lessons":lessons,"counts":{"reviews":len(reviews),"open":sum(x["status"] in {"proposed","approved","collecting","promising"} for x in recommendations),"supported":sum(x["status"]=="supported" for x in recommendations),"rejected":sum(x["status"] in {"rejected","dismissed"} for x in recommendations)}}


def compact_memory(path: str | Path, trend: dict[str,Any]) -> dict[str,Any]:
    summary=memory_summary(path,trend)
    return {"previousReviews":[{"generatedAt":x["generated_at"],"regime":x["regime"],"conclusion":x["report"][:600]} for x in summary["reviews"][:3]],"openRecommendations":[{key:x.get(key) for key in ("id","title","hypothesis","test","falsifier","linked_candidate_id","decision","status","outcome")} for x in summary["recommendations"] if x["status"] in {"proposed","approved","collecting","promising"}][:10],"lessons":[{"conclusion":x["conclusion"],"evidence":json.loads(x["evidence_json"])} for x in summary["lessons"][:10]],"reviewReasons":summary["reviewReasons"]}
