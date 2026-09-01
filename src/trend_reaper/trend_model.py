from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
from .market_state import slope_pp


FEATURES = ["breadth1h","breadth24h","breadth7d","breadth1hSlope6h","breadth24hSlope6h","breadth7dSlope6h","horizonGap7d24h","reboundGap1h24h","median1h","median24h","median7d","dispersion24h","top50Breadth24h","midCapBreadth24h","largeMidDivergence","moveConcentrationTop10","marketCapWeightedBreadth24h","volumeWeightedBreadth24h","breadthAcceleration6h","cgVolumeBreadth","binanceVolumeBreadth","hlVolumeBreadth","volumeConsensus","priceVolumeDivergence","medianFunding","positiveFundingShare","medianPremium"]
SIMPLE_FEATURES = ["btcReturn24h", "breadth24h", "moveConcentrationTop10"]


def _directional_prospective_metrics(returns: list[float], expected: str, positive_base_rate: float | None) -> dict[str, float | None]:
    """Score a frozen candidate against the base rate for its declared direction."""
    direction = 1 if expected == "positive" else -1
    hit_rate = sum(value * direction > 0 for value in returns) / len(returns) if returns else None
    directional_base = positive_base_rate if expected == "positive" else (1-positive_base_rate if positive_base_rate is not None else None)
    average_return = sum(returns)/len(returns) if returns else None
    return {
        "hitRate": hit_rate,
        "baseDirectionalRate": directional_base,
        "directionalRateLift": hit_rate-directional_base if hit_rate is not None and directional_base is not None else None,
        "averageReturn": average_return,
        "directionAdjustedAverageReturn": direction*average_return if average_return is not None else None,
    }


def _enrich_sequence(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    enriched=[]
    for index,row in enumerate(rows):
        item=dict(row); prefix=rows[max(0,index-32):index+1]
        for source,target in (("breadth1h","breadth1hSlope6h"),("breadth24h","breadth24hSlope6h"),("breadth7d","breadth7dSlope6h")):
            item[target]=slope_pp(prefix,source)
        b1,b24,b7=item.get("breadth1h"),item.get("breadth24h"),item.get("breadth7d")
        item["horizonGap7d24h"]=None if b7 is None or b24 is None else float(b7)-float(b24)
        item["reboundGap1h24h"]=None if b1 is None or b24 is None else float(b1)-float(b24)
        volumes=[item.get(key) for key in ("cgVolumeBreadth","binanceVolumeBreadth","hlVolumeBreadth") if item.get(key) is not None]
        item["volumeConsensus"]=sum(float(value) for value in volumes)/len(volumes) if volumes else None
        enriched.append(item)
    return enriched


def _matrix(rows: list[dict[str, Any]], features: list[str] | None = None) -> tuple[np.ndarray,np.ndarray,np.ndarray]:
    selected = features or FEATURES
    raw=np.array([[np.nan if row.get(k) is None else float(row[k]) for k in selected] for row in rows],dtype=float)
    med=np.nanmedian(raw,axis=0); med=np.where(np.isnan(med),0,med)
    raw=np.where(np.isnan(raw),med,raw)
    scale=np.std(raw,axis=0); scale=np.where(scale<1e-9,1,scale)
    return (raw-med)/scale,med,scale


def _fit(x: np.ndarray,y: np.ndarray,penalty: float=1.0) -> np.ndarray:
    design=np.column_stack([np.ones(len(x)),x]); weights=np.zeros(design.shape[1])
    for _ in range(900):
        z=np.clip(design@weights,-30,30); p=1/(1+np.exp(-z))
        gradient=design.T@(p-y)/len(y); gradient[1:]+=penalty*weights[1:]/len(y)
        weights-=0.08*gradient
    return weights


def _predict(x: np.ndarray,w: np.ndarray) -> np.ndarray:
    return 1/(1+np.exp(-np.clip(np.column_stack([np.ones(len(x)),x])@w,-30,30)))


def _cohort(values: np.ndarray) -> dict[str,Any]:
    return {"samples":int(len(values)),"positiveRate":float(np.mean(values>0)) if len(values) else None,"averageReturn":float(np.mean(values)) if len(values) else None,"medianReturn":float(np.median(values)) if len(values) else None}


def _unresolved_counts(event_starts: list[datetime],events: list[float | None],latest_time: datetime | None,horizon: int) -> tuple[int,int]:
    if latest_time is None:
        return (0,0)
    pending=sum(result is None and (latest_time-started).total_seconds()/3600<=horizon+.3 for started,result in zip(event_starts,events))
    censored=sum(result is None and (latest_time-started).total_seconds()/3600>horizon+.3 for started,result in zip(event_starts,events))
    return pending,censored


def _model_metrics(rows: list[dict[str, Any]], y: np.ndarray, features: list[str]) -> dict[str, Any]:
    x, _, _ = _matrix(rows, features)
    split = max(20, int(len(x) * .7))
    train_x, test_x = x[:split], x[split:]
    train_y, test_y = y[:split], y[split:]
    weights = _fit(train_x, train_y)
    probabilities = _predict(test_x, weights)
    folds = []
    for end in range(max(30, int(len(x) * .55)), len(x), max(1, int(len(x) * .15))):
        test_end = min(len(x), end + max(5, int(len(x) * .15)))
        if test_end - end < 5:
            continue
        fold_weights = _fit(x[:end], y[:end])
        fold_probabilities = _predict(x[end:test_end], fold_weights)
        folds.append({
            "accuracy": float(np.mean((fold_probabilities >= .5) == y[end:test_end])),
            "brier": float(np.mean((fold_probabilities - y[end:test_end]) ** 2)),
            "samples": int(test_end - end),
        })
    return {
        "features": features,
        "accuracy": float(np.mean((probabilities >= .5) == test_y)) if len(test_y) else None,
        "brier": float(np.mean((probabilities - test_y) ** 2)) if len(test_y) else None,
        "folds": folds,
    }


def _pattern_funnel(rows: list[dict[str,Any]], returns: np.ndarray, horizon: int, current: dict[str,Any]) -> list[dict[str,Any]]:
    n=len(rows); d_end=max(20,int(n*.5)); v_end=max(d_end+5,int(n*.75)); candidates=[]
    for feature in FEATURES:
        discovery=np.array([np.nan if row.get(feature) is None else float(row[feature]) for row in rows[:d_end]])
        usable=discovery[np.isfinite(discovery)]
        if len(usable)<20 or np.std(usable)<1e-9: continue
        for quantile,operator in ((.2,"below"),(.35,"below"),(.65,"above"),(.8,"above")):
            threshold=float(np.quantile(usable,quantile))
            masks=[]
            for start,end in ((0,d_end),(d_end,v_end),(v_end,n)):
                values=np.array([np.nan if row.get(feature) is None else float(row[feature]) for row in rows[start:end]])
                masks.append(np.isfinite(values)&(values<=threshold if operator=="below" else values>=threshold))
            cohorts=[]
            for (start,end),mask in zip(((0,d_end),(d_end,v_end),(v_end,n)),masks): cohorts.append(_cohort(returns[start:end][mask]))
            if cohorts[0]["samples"]<8 or cohorts[1]["samples"]<4 or cohorts[2]["samples"]<4: continue
            direction=1 if cohorts[0]["averageReturn"]>0 else -1
            consistent=all((cohort["averageReturn"] or 0)*direction>0 for cohort in cohorts)
            holdout_base=_cohort(returns[v_end:])
            lift=(cohorts[2]["positiveRate"]-(holdout_base["positiveRate"] or 0)) if direction>0 else ((1-cohorts[2]["positiveRate"])-(1-(holdout_base["positiveRate"] or 0)))
            active=current.get(feature) is not None and (float(current[feature])<=threshold if operator=="below" else float(current[feature])>=threshold)
            candidates.append({"id":f"{horizon}:{feature}:{operator}:{quantile}","horizon":horizon,"feature":feature,"operator":operator,"threshold":threshold,"expected":"positive" if direction>0 else "negative","discovery":cohorts[0],"validation":cohorts[1],"holdout":cohorts[2],"holdoutLift":lift,"consistent":consistent,"activeNow":active,"status":"forward_candidate" if consistent and lift>.05 else "exploratory" if consistent else "failed_validation"})
    candidates.sort(key=lambda x:(x["status"]=="forward_candidate",x["consistent"],abs(x["holdout"]["averageReturn"] or 0),x["holdoutLift"]),reverse=True)
    return candidates[:8]


def build_market_outlook(project_root: str | Path,current: dict[str,Any],prospective: list[dict[str,Any]],metric_integrity: dict[str,Any] | None = None) -> dict[str,Any]:
    source=Path(project_root)/"data/research/major_trend_historical_features.json"
    if not source.exists(): return {"status":"history_missing","horizons":[],"current":{}}
    historical=_enrich_sequence(json.loads(source.read_text(encoding="utf-8"))["rows"])
    prospective=_enrich_sequence(prospective)
    current=prospective[-1] if prospective else _enrich_sequence([current])[-1]
    results=[]; current_probabilities={}; pattern_candidates=[]; frozen_models={}; frozen_unconditional={}
    for horizon in (12,24,48):
        sample=[]
        for index,row in enumerate(historical):
            if index+horizon>=len(historical) or row.get("btcPrice") is None or historical[index+horizon].get("btcPrice") is None: continue
            target=historical[index+horizon]["btcPrice"]/row["btcPrice"]-1
            sample.append((row,target))
        # Non-overlapping observations prevent an hourly rally from becoming 24 identical tests.
        sample=sample[::horizon]
        rows=[x[0] for x in sample]; returns=np.array([x[1] for x in sample]); y=(returns>0).astype(float)
        x,med,scale=_matrix(rows); split=max(20,int(len(x)*.7)); train_x,test_x=x[:split],x[split:]; train_y,test_y=y[:split],y[split:]
        weights=_fit(train_x,train_y); probabilities=_predict(test_x,weights)
        predictions=probabilities>=.5
        model_accuracy=float(np.mean(predictions==test_y)) if len(test_y) else None
        momentum=np.array([(row.get("btcReturn24h") or 0)>0 for row in rows[split:]])
        breadth=np.array([(row.get("breadth24h") or 0)>=50 for row in rows[split:]])
        base_rate=float(max(np.mean(test_y),1-np.mean(test_y))) if len(test_y) else None
        full_weights=_fit(x,y)
        vector=np.array([[0 if current.get(k) is None else float(current[k]) for k in FEATURES]])
        vector=(vector-med)/scale
        probability=float(_predict(vector,full_weights)[0]); current_probabilities[str(horizon)]=probability
        simple_x,simple_med,simple_scale=_matrix(rows,SIMPLE_FEATURES)
        frozen_models[horizon]={"full":(full_weights,med,scale,FEATURES),"simple":(_fit(simple_x,y),simple_med,simple_scale,SIMPLE_FEATURES)}
        frozen_unconditional[horizon]=float(np.mean(y)) if len(y) else .5
        full_metrics = _model_metrics(rows, y, FEATURES)
        simple_metrics = _model_metrics(rows, y, SIMPLE_FEATURES)
        paired_folds = []
        for full_fold, simple_fold in zip(full_metrics["folds"], simple_metrics["folds"]):
            paired_folds.append({
                "samples": full_fold["samples"],
                "fullAccuracy": full_fold["accuracy"],
                "simpleAccuracy": simple_fold["accuracy"],
                "fullBrier": full_fold["brier"],
                "simpleBrier": simple_fold["brier"],
                "fullWinsBoth": full_fold["accuracy"] > simple_fold["accuracy"] and full_fold["brier"] < simple_fold["brier"],
            })
        results.append({"horizon":horizon,"historicalSamples":len(sample),"holdoutSamples":len(test_y),"modelAccuracy":model_accuracy,"brier":float(np.mean((probabilities-test_y)**2)) if len(test_y) else None,"baseRateAccuracy":base_rate,"momentumAccuracy":float(np.mean(momentum==test_y)) if len(test_y) else None,"breadthAccuracy":float(np.mean(breadth==test_y)) if len(test_y) else None,"timeFolds":[fold["accuracy"] for fold in full_metrics["folds"]],"currentPositiveProbability":probability,"status":"preliminary" if len(test_y)<50 else "discovery_supported" if model_accuracy and model_accuracy>max(base_rate or 0,float(np.mean(momentum==test_y)))+.03 else "no_incremental_edge","ablation":{"status":"collecting","full":{"accuracy":full_metrics["accuracy"],"brier":full_metrics["brier"]},"simple":{"accuracy":simple_metrics["accuracy"],"brier":simple_metrics["brier"]},"folds":paired_folds,"fullWinsBothFolds":sum(fold["fullWinsBoth"] for fold in paired_folds),"requiredWins":3,"requiredFolds":4}})
        pattern_candidates.extend(_pattern_funnel(rows,returns,horizon,current))

    # Evaluate frozen historical-model probabilities on clean live outcomes when mature.
    prospective_results=[]
    for horizon in (12,24,48):
        matured=[]; last_started=None
        for row in prospective:
            start=datetime.fromisoformat(row["capturedAt"])
            if last_started is not None and (start-last_started).total_seconds()/3600<horizon:
                continue
            future=next((x for x in prospective if 0<=((datetime.fromisoformat(x["capturedAt"])-start).total_seconds()/3600-horizon)<=0.3 and x.get("btcPrice") and row.get("btcPrice")),None)
            if future:
                matured.append(future["btcPrice"]/row["btcPrice"]-1)
                last_started=start
        prospective_results.append({"horizon":horizon,"matured":len(matured),"positiveRate":sum(x>0 for x in matured)/len(matured) if matured else None,"averageReturn":sum(matured)/len(matured) if matured else None})
    prospective_baselines={item["horizon"]:item["positiveRate"] for item in prospective_results}
    prospective_ablation=[]
    for horizon,models in frozen_models.items():
        observations=[]; last_started=None
        for index,row in enumerate(prospective):
            started=datetime.fromisoformat(row["capturedAt"])
            if last_started is not None and (started-last_started).total_seconds()/3600<horizon:
                continue
            prior_24h=next((item for item in reversed(prospective[:index]) if 23.7<=((started-datetime.fromisoformat(item["capturedAt"])).total_seconds()/3600)<=24.3 and item.get("btcPrice") and row.get("btcPrice")),None)
            if row.get("btcReturn24h") is None and prior_24h is None:
                continue
            future=next((item for item in prospective[index+1:] if horizon<=((datetime.fromisoformat(item["capturedAt"])-started).total_seconds()/3600)<=horizon+.3 and item.get("btcPrice") and row.get("btcPrice")),None)
            if not future:
                continue
            enriched=dict(row)
            if enriched.get("btcReturn24h") is None:
                enriched["btcReturn24h"]=row["btcPrice"]/prior_24h["btcPrice"]-1
            target=1.0 if future["btcPrice"]>row["btcPrice"] else 0.0; record={"target":target}
            for name,(weights,center,scale_values,features) in models.items():
                vector=np.array([[0 if enriched.get(key) is None else float(enriched[key]) for key in features]])
                record[name]=float(_predict((vector-center)/scale_values,weights)[0])
            observations.append(record); last_started=started
        folds=[]; fold_size=10
        for start in range(0,len(observations)-fold_size+1,fold_size):
            fold=observations[start:start+fold_size]; targets=np.array([item["target"] for item in fold]); full=np.array([item["full"] for item in fold]); simple=np.array([item["simple"] for item in fold])
            full_accuracy=float(np.mean((full>=.5)==targets)); simple_accuracy=float(np.mean((simple>=.5)==targets)); full_brier=float(np.mean((full-targets)**2)); simple_brier=float(np.mean((simple-targets)**2))
            folds.append({"number":len(folds)+1,"samples":fold_size,"fullAccuracy":full_accuracy,"simpleAccuracy":simple_accuracy,"fullBrier":full_brier,"simpleBrier":simple_brier,"fullWinsBoth":full_accuracy>simple_accuracy and full_brier<simple_brier})
        targets=np.array([item["target"] for item in observations]); full_values=np.array([item["full"] for item in observations]); base_probability=frozen_unconditional[horizon]
        calibration={"requiredStarts":20,"matured":len(observations),"modelBrier":float(np.mean((full_values-targets)**2)) if len(targets) else None,"unconditionalBrier":float(np.mean((base_probability-targets)**2)) if len(targets) else None,"modelAccuracy":float(np.mean((full_values>=.5)==targets)) if len(targets) else None,"unconditionalAccuracy":float(np.mean(((base_probability>=.5)*np.ones(len(targets)))==targets)) if len(targets) else None,"unconditionalProbability":base_probability,"status":"collecting" if len(observations)<20 else "passed" if float(np.mean((full_values-targets)**2))<float(np.mean((base_probability-targets)**2)) and float(np.mean((full_values>=.5)==targets))>float(np.mean(((base_probability>=.5)*np.ones(len(targets)))==targets)) else "failed"}
        prospective_ablation.append({"horizon":horizon,"matured":len(observations),"foldSize":fold_size,"completedFolds":len(folds),"folds":folds,"fullWinsBothFolds":sum(item["fullWinsBoth"] for item in folds),"calibrationGate":calibration})
    pattern_candidates.sort(key=lambda x:(x["status"]=="forward_candidate",x["activeNow"],abs(x["holdout"]["averageReturn"] or 0)),reverse=True)
    for candidate in pattern_candidates:
        events=[]; event_starts=[]; previous_match=False; last_event=None
        for index,row in enumerate(prospective):
            value=row.get(candidate["feature"])
            matches=value is not None and (float(value)<=candidate["threshold"] if candidate["operator"]=="below" else float(value)>=candidate["threshold"])
            started=datetime.fromisoformat(row["capturedAt"])
            eligible=last_event is None or (started-last_event).total_seconds()/3600>=candidate["horizon"]
            if matches and not previous_match and eligible:
                future=next((x for x in prospective[index+1:] if candidate["horizon"]<=((datetime.fromisoformat(x["capturedAt"])-started).total_seconds()/3600)<=candidate["horizon"]+.3 and x.get("btcPrice") and row.get("btcPrice")),None)
                result=future["btcPrice"]/row["btcPrice"]-1 if future else None
                events.append(result); event_starts.append(started); last_event=started
            previous_match=matches
        matured=[x for x in events if x is not None]; direction=1 if candidate["expected"]=="positive" else -1
        matured_times=[started.isoformat() for started,result in zip(event_starts,events) if result is not None]
        latest_time=datetime.fromisoformat(prospective[-1]["capturedAt"]) if prospective else None
        pending,censored=_unresolved_counts(event_starts,events,latest_time,candidate["horizon"])
        hits=sum(x*direction>0 for x in matured)
        baseline=prospective_baselines.get(candidate["horizon"])
        metrics=_directional_prospective_metrics(matured,candidate["expected"],baseline)
        hit_rate=metrics["hitRate"]
        candidate["prospective"]={"evaluationVersion":"directional-benchmark-v2","registered":len(events),"matured":len(matured),"pending":pending,"censored":censored,"maturedEpisodeTimes":matured_times,**metrics,"basePositiveRate":baseline}
        if len(matured)>=20:
            candidate["status"]="prospectively_supported" if hits/len(matured)>=.6 else "prospectively_rejected" if hits/len(matured)<.5 else "inconclusive"
    visible_candidates = pattern_candidates[:12]
    candidate_map = {item["id"]: item for item in visible_candidates}
    concentration_ids = ["12:moveConcentrationTop10:below:0.35", "12:moveConcentrationTop10:below:0.2"]
    concentration_members = [candidate_map[item] for item in concentration_ids if item in candidate_map]
    volume_baselines_ready = all(current.get(key) is not None for key in ("cgVolumeBreadth", "binanceVolumeBreadth", "hlVolumeBreadth"))
    integrity_passed=(metric_integrity or {}).get("status")=="passed"
    research_tests = {
        "concentrationStability": {
            "status": "collecting" if len(concentration_members) == 2 else "definition_missing",
            "candidateIds": concentration_ids,
            "requiredMaturedPerThreshold": 10,
            "members": [{"id": item["id"], **item["prospective"]} for item in concentration_members],
            "decisionRule": "Both thresholds must beat the contemporaneous 12h positive-rate base and retain mean forward return above zero.",
        },
        "crossSourceVolume": {
            "status": "ready_to_register" if volume_baselines_ready and integrity_passed else "waiting_for_integrity" if volume_baselines_ready else "waiting_for_baselines",
            "availableSources": sum(current.get(key) is not None for key in ("cgVolumeBreadth", "binanceVolumeBreadth", "hlVolumeBreadth")),
            "requiredSources": 3,
            "integrityStatus":(metric_integrity or {}).get("status","unavailable"),
            "auditedBoundaries":(metric_integrity or {}).get("auditedBoundaries",0),
            "requiredAuditBoundaries":(metric_integrity or {}).get("requiredBoundaries",20),
            "failedBoundaries":(metric_integrity or {}).get("failedBoundaries",0),
            "decisionRule": "Do not register the test until all source-relative baselines are available and the 20-boundary metric-integrity audit passes.",
        },
        "modelAblation": {
            "status": "collecting",
            "simpleFeatures": SIMPLE_FEATURES,
            "requiredFolds": 4,
            "fullModelMustWinBothMetricsIn": 3,
            "historicalReference": [{"horizon": item["horizon"], **item["ablation"]} for item in results],
            "prospective": prospective_ablation,
        },
    }
    return {"status":"discovery_model","featureContract":FEATURES,"historicalWindow":{"start":historical[0]["capturedAt"],"end":historical[-1]["capturedAt"],"rows":len(historical)},"horizons":results,"current":{"positiveProbability":current_probabilities},"prospective":prospective_results,"candidatePatterns":visible_candidates,"researchTests":research_tests,"contract":"Thresholds are pre-limited to 20/35/65/80th discovery quantiles. Validation and final holdout remain chronologically untouched; only prospective outcomes may validate a candidate."}
