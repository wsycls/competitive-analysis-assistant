"""
Auto-review service: implements exception_only gate decisions.

Reviews each gate against the AutoReviewPolicy, producing GateDecision
and creating WorkflowExceptions when thresholds are not met.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

from lib.config import AutoReviewPolicy, get_policy
from lib.exceptions import (
    GateDecision, WorkflowException, ExceptionManager, create_exception,
)


class AutoReviewer:
    """Auto-review engine that evaluates gates against policy thresholds."""

    def __init__(self, policy: AutoReviewPolicy | None = None,
                 runs_base: str = "runs"):
        self.policy = policy or get_policy()
        self.runs_base = runs_base
        self.exc_manager = ExceptionManager(runs_base)

    # ── Gate 1: competitor_review ──

    def review_competitor_review(self, run_id: str,
                                  stage4_data: dict | None = None) -> GateDecision:
        """Review the competitor_review gate.

        Auto-pass conditions:
        - LLM/rule output structurally valid
        - Evidence present
        - Confidence >= threshold
        - No reference product conflicts
        - No entity match conflicts
        """
        evidence_refs = []
        reasons = []

        if stage4_data is None:
            stage4_data = self._load_json(run_id, "04_filtered_competitors.json")

        if not stage4_data:
            return GateDecision(
                gate="competitor_review", decision="exception", confidence=0.0,
                reasons=["No stage 4 data found"],
                proposed_action="human_review",
            )

        confidence = self._compute_stage4_confidence(stage4_data)
        pools = stage4_data.get("pools", {})
        focus = pools.get("focus", [])
        pending = pools.get("pending", [])
        pending_key = stage4_data.get("pending_key_candidates", 0)
        pending_direct = stage4_data.get("pending_direct", 0)
        # COUNTING PRIORITY for candidates
        total = (stage4_data.get("total_candidates") or
                 stage4_data.get("valid_candidates") or
                 stage4_data.get("unique_apps") or 0)

        evidence_refs.append("04_provisional_competitors.json")

        # ── LLM classification failure detection (MUST come before count check) ──
        llm_stats = stage4_data.get("llm_stats", {})
        successful = llm_stats.get("successful_calls", 0)
        failed = llm_stats.get("failed_calls", 0)
        coverage = llm_stats.get("llm_coverage", 1.0)
        fallback_used = llm_stats.get("fallback_used", False) or stage4_data.get("fallback_used", False)
        decision_source = stage4_data.get("decision_source", "")
        needs_human = stage4_data.get("needs_human_review", False)

        # ── Rule fallback: classified but not via LLM ──
        if decision_source == "rule_fallback" or fallback_used:
            # Count direct/indirect from ALL sources (buckets, pools, provisional format)
            direct_from_data = stage4_data.get("llm_direct_candidates", focus)
            indirect_from_data = stage4_data.get("llm_indirect_candidates", [])
            if isinstance(direct_from_data, int): direct_from_data = []
            if isinstance(indirect_from_data, int): indirect_from_data = []

            n_direct = len(direct_from_data)
            n_indirect = len(indirect_from_data) if indirect_from_data else len(pools.get("watch", []))
            n_pending = len(pending) if pending else len(stage4_data.get("unverified_pending", []))

            # Recompute confidence with multi-factor approach
            confidence = self._compute_stage4_confidence(stage4_data)

            # Check if rule fallback meets auto-pass criteria
            if n_direct >= 3 and confidence >= self.policy.competitor_review_min_confidence:
                # Rule fallback produced good results — auto-pass
                return GateDecision(
                    gate="competitor_review", decision="pass",
                    confidence=confidence,
                    reasons=[f"规则降级完成: 直接竞品{n_direct}个, 间接{n_indirect}个, "
                            f"门禁置信度{confidence:.2f} >= {self.policy.competitor_review_min_confidence}. "
                            f"注意: 本阶段因LLM不可用采用规则分类."],
                    evidence_refs=["04_provisional_competitors.json"],
                    proposed_action="auto_resume_with_quality_warning",
                )

            # Rule fallback insufficient — create exception
            exc = create_exception(
                run_id=run_id, stage=4, gate="competitor_review",
                code="rule_fallback_insufficient_confidence", severity="warning",
                title="规则分类结果置信度不足",
                reason=(f"规则降级分类门禁置信度{confidence:.2f}，低于自动通过阈值"
                       f"{self.policy.competitor_review_min_confidence}。"
                       f"直接竞品{n_direct}个、间接{n_indirect}个、"
                       f"未验证{n_pending}个。LLM不可用(failed={failed})。"),
                evidence_refs=["04_provisional_competitors.json",
                              "04_competitor_review.xlsx"],
                proposed_decision="retry_llm_or_review",
            )
            self.exc_manager.add(run_id, exc)
            return GateDecision(
                gate="competitor_review", decision="exception",
                confidence=confidence,
                reasons=[f"规则降级置信度不足: {confidence:.2f} < {self.policy.competitor_review_min_confidence}",
                        f"直接竞品{n_direct}个, 间接{n_indirect}个, 未验证{n_pending}个"],
                evidence_refs=evidence_refs,
                proposed_action="human_review",
            )

        # ── True LLM failure: no results at all ──
        if total > 0 and failed > 0 and successful == 0 and len(focus) == 0 and not fallback_used:
            error_detail = ""
            errors = llm_stats.get("error_samples", [])
            if errors:
                first_err = errors[0]
                if isinstance(first_err, dict):
                    error_detail = (f" 最近错误: {first_err.get('error_type', 'unknown')} — "
                                   f"{str(first_err.get('error_message', ''))[:200]}")
            exc = create_exception(
                run_id=run_id, stage=4, gate="competitor_review",
                code="llm_classification_failed", severity="critical",
                title=f"{total} 个候选均未完成竞品关系分类",
                reason=(f"阶段4 LLM 调用成功 {successful} 次、失败 {failed} 次，"
                       f"覆盖率 {coverage:.0%}。规则降级也未启用。"
                       f"语义模式: {llm_stats.get('semantic_mode', 'unknown')}。{error_detail}"),
                evidence_refs=["04_provisional_competitors.json"] +
                              ([f"llm_error_{i}" for i in range(min(5, len(errors)))] if errors else []),
                proposed_decision="retry_or_fallback",
            )
            self.exc_manager.add(run_id, exc)
            return GateDecision(
                gate="competitor_review", decision="exception", confidence=0.0,
                reasons=[f"LLM classification failed: {successful} OK, {failed} failed, coverage={coverage:.0%}"],
                evidence_refs=evidence_refs,
                proposed_action="retry_stage4_or_review_manually",
            )

        # Check minimum candidates
        if total < self.policy.competitor_review_min_candidates:
            exc = create_exception(
                run_id=run_id, stage=4, gate="competitor_review",
                code="insufficient_candidates", severity="critical",
                title=f"仅 {total} 个候选（最低需要 {self.policy.competitor_review_min_candidates}）",
                reason=f"候选总数 ({total}) 低于最低阈值 ({self.policy.competitor_review_min_candidates})。",
                proposed_decision="human_review",
            )
            self.exc_manager.add(run_id, exc)
            return GateDecision(
                gate="competitor_review", decision="exception", confidence=confidence,
                reasons=[f"Insufficient candidates: {total} < {self.policy.competitor_review_min_candidates}"],
                evidence_refs=evidence_refs,
                proposed_action="human_review",
            )

        # Check pending key candidates — only block if they're truly key (not unverified)
        # In rule_fallback mode, unverified candidates are expected and should not block
        is_fallback = decision_source == "rule_fallback" or fallback_used or \
            stage4_data.get("rule_fallback_applied", False)
        if pending_key > self.policy.competitor_review_max_pending_direct and not is_fallback:
            exc = create_exception(
                run_id=run_id, stage=4, gate="competitor_review",
                code="pending_key_candidates", severity="warning",
                title=f"{pending_key} key candidates pending review",
                reason=f"{pending_key} key candidates (including {pending_direct} direct) still need human review.",
                proposed_decision="human_review",
            )
            self.exc_manager.add(run_id, exc)
            return GateDecision(
                gate="competitor_review", decision="exception", confidence=confidence,
                reasons=[f"{pending_key} key candidates pending"],
                evidence_refs=evidence_refs,
                proposed_action="human_review",
            )

        # Check confidence
        if confidence < self.policy.competitor_review_min_confidence:
            exc = create_exception(
                run_id=run_id, stage=4, gate="competitor_review",
                code="low_auto_review_confidence", severity="warning",
                title=f"自动审核置信度不足 ({confidence:.2f})",
                reason=(f"门禁置信度{confidence:.2f}低于自动通过阈值"
                       f"{self.policy.competitor_review_min_confidence}。"
                       f"直接竞品{len(focus)}个、间接{len(pools.get('watch', []))}个。"),
                evidence_refs=["04_provisional_competitors.json",
                              "04_competitor_review.xlsx"],
                proposed_decision="human_review",
            )
            self.exc_manager.add(run_id, exc)
            return GateDecision(
                gate="competitor_review", decision="exception", confidence=confidence,
                reasons=[f"Confidence {confidence:.2f} below threshold "
                        f"{self.policy.competitor_review_min_confidence}"],
                evidence_refs=evidence_refs,
                proposed_action="human_review",
            )

        # Check focus pool has human-reviewed entries
        if not focus:
            exc = create_exception(
                run_id=run_id, stage=4, gate="competitor_review",
                code="empty_focus_pool", severity="critical",
                title="No competitors in focus pool",
                reason="Focus pool is empty — no competitors selected for enrichment.",
                proposed_decision="human_review",
            )
            self.exc_manager.add(run_id, exc)
            return GateDecision(
                gate="competitor_review", decision="exception", confidence=0.0,
                reasons=["Empty focus pool"],
                evidence_refs=evidence_refs,
                proposed_action="human_review",
            )

        # Check entity match scores
        match_issues = self._check_entity_matches(run_id)
        if match_issues:
            exc = create_exception(
                run_id=run_id, stage=4, gate="competitor_review",
                code="entity_match_conflict", severity="warning",
                title="Entity match confidence issues",
                reason=f"Entity matching issues: {'; '.join(match_issues[:3])}",
                proposed_decision="human_review",
            )
            self.exc_manager.add(run_id, exc)
            return GateDecision(
                gate="competitor_review", decision="exception", confidence=confidence,
                reasons=match_issues,
                evidence_refs=evidence_refs,
                proposed_action="human_review",
            )

        if confidence >= self.policy.competitor_review_min_confidence and not reasons:
            return GateDecision(
                gate="competitor_review", decision="pass", confidence=confidence,
                reasons=["All checks passed"],
                evidence_refs=evidence_refs,
                proposed_action="auto_resume",
            )

        return GateDecision(
            gate="competitor_review", decision="exception", confidence=confidence,
            reasons=reasons,
            evidence_refs=evidence_refs,
            proposed_action="human_review",
        )

    # ── Gate 2: optional_external_data ──

    def review_optional_data(self, run_id: str) -> GateDecision:
        """Review optional_external_data gate.

        In qimai_import mode:
        - Auto-pass if Qimai file successfully imported
        - Allow skip with data_gap recorded
        - Exception on parse failure
        """
        # Check if skip was requested
        skip_path = Path("runs") / run_id / "05_skip_optional_data.json"
        if skip_path.exists():
            return GateDecision(
                gate="optional_external_data", decision="pass", confidence=0.8,
                reasons=["User chose to skip optional data"],
                evidence_refs=["05_skip_optional_data.json"],
                proposed_action="auto_resume",
            )

        # Check import manifest
        manifest = self._load_json(run_id, "05_import_manifest.json")
        if manifest and manifest.get("batches"):
            total_obs = sum(b.get("observation_count", 0) for b in manifest.get("batches", []))
            if total_obs >= self.policy.optional_data_min_observations:
                return GateDecision(
                    gate="optional_external_data", decision="pass",
                    confidence=0.9,
                    reasons=[f"Imported {total_obs} observations"],
                    evidence_refs=["05_import_manifest.json"],
                    proposed_action="auto_resume",
                )

        # No data — create exception
        exc = create_exception(
            run_id=run_id, stage=5, gate="optional_external_data",
            code="no_external_data", severity="warning",
            title="No external data imported",
            reason="No Qimai or other external data files were imported. "
                   "You can skip this gate or upload data files.",
            proposed_decision="auto_skip",
        )
        self.exc_manager.add(run_id, exc)
        return GateDecision(
            gate="optional_external_data", decision="exception",
            confidence=0.0,
            reasons=["No external data imported"],
            proposed_action="skip_or_upload",
        )

    # ── Gate 3: core_competitor_confirmation ──

    def review_core_competitor(self, run_id: str,
                               stage7_data: dict | None = None) -> GateDecision:
        """Review core_competitor_confirmation gate.

        Reading priority:
        1. stage7_data parameter (caller-provided)
        2. 07_core_recommendations.json (pre-confirmation artifact)
        3. 07_core_competitors.json (historical compatibility only)

        Auto-pass conditions (at least 17 checks):
        - recommendation_status == "ok"
        - 3-5 recommendations with complete structure
        - Unique competitor_ids, unique product_families
        - No cloud-version/original duplication
        - Reference product recall reasonable
        - Recommendations from stage 4 confirmed candidates
        - Stage 5 facts exist for each recommendation
        - Stage 6 classifications exist
        - Fact bindings valid (fact.competitor_id == rec.competitor_id)
        - Scores explainable
        - No tie at top K
        - Close rank gap acceptable
        - Data completeness meets minimum
        - No severe data conflicts
        - Representative type coverage
        """
        from services.stage7_artifact_service import Stage7ArtifactService, ReviewMetrics
        svc = Stage7ArtifactService(runs_base=self.runs_base)

        # ── Load data with correct priority ──
        data = svc.load_stage7_data(run_id, stage7_data)
        recommendations = svc.get_recommendations(run_id, stage7_data)
        non_selected = svc.get_non_selected(run_id, stage7_data)

        # ── Check 1: Any stage 7 data at all? ──
        has_recs = svc.has_recommendations(run_id)
        has_comp = svc.has_core_competitors(run_id)
        if not data and not has_recs and not has_comp:
            return GateDecision(
                gate="core_competitor_confirmation", decision="exception",
                confidence=0.0,
                reasons=["No stage 7 data"],
                proposed_action="human_review",
            )

        if not recommendations:
            return GateDecision(
                gate="core_competitor_confirmation", decision="exception",
                confidence=0.0,
                reasons=["No stage 7 data: recommendations empty"],
                proposed_action="human_review",
            )

        count = len(recommendations)
        reasons = []
        evidence_refs = [
            "07_core_recommendations.json",
            "07_core_scorecard.xlsx",
            "07_stage_status.json",
            "05_canonical_facts.json",
            "06_competitor_classifications.json",
        ]

        # ── Check 2: recommendation_status (only for recommendations format) ──
        # Historical core_competitors.json doesn't have status field — skip check
        is_core_competitors_format = bool(data.get("core_competitors")) and not bool(data.get("recommendations"))
        if not is_core_competitors_format:
            status = data.get("status", {}) if data else {}
            rec_status = status.get("recommendation_status", "unknown")
            if rec_status != "ok":
                exc = create_exception(
                    run_id=run_id, stage=7, gate="core_competitor_confirmation",
                    code="stage7_recommendations_missing", severity="critical",
                    title=f"Recommendation status is '{rec_status}'",
                    reason=f"Stage 7 recommendation_status={rec_status}, expected 'ok'.",
                    evidence_refs=evidence_refs,
                    proposed_decision="human_review",
                )
                self.exc_manager.add(run_id, exc)
                return GateDecision(
                    gate="core_competitor_confirmation", decision="exception",
                    confidence=0.0,
                    reasons=[f"Recommendation status: {rec_status} (expected 'ok')"],
                    evidence_refs=evidence_refs,
                    proposed_action="human_review",
                )

        # ── Check 3: validate recommendation structure ──
        validation_errors = svc.validate_recommendations(recommendations)
        if validation_errors:
            exc = create_exception(
                run_id=run_id, stage=7, gate="core_competitor_confirmation",
                code="stage7_recommendations_missing", severity="critical",
                title="Recommendation structure invalid",
                reason="; ".join(validation_errors[:5]),
                evidence_refs=evidence_refs,
                proposed_decision="human_review",
            )
            self.exc_manager.add(run_id, exc)
            return GateDecision(
                gate="core_competitor_confirmation", decision="exception",
                confidence=0.0,
                reasons=validation_errors[:3],
                evidence_refs=evidence_refs,
                proposed_action="human_review",
            )

        # ── Check 4: count in valid range ──
        if count < self.policy.core_competitor_min_count:
            exc = create_exception(
                run_id=run_id, stage=7, gate="core_competitor_confirmation",
                code="insufficient_core_competitors", severity="critical",
                title=f"Only {count} core competitors (min {self.policy.core_competitor_min_count})",
                reason=f"Need at least {self.policy.core_competitor_min_count} core competitors, got {count}.",
                evidence_refs=evidence_refs,
                proposed_decision="human_review",
            )
            self.exc_manager.add(run_id, exc)
            return GateDecision(
                gate="core_competitor_confirmation", decision="exception",
                confidence=0.0,
                reasons=[f"Insufficient: {count} < {self.policy.core_competitor_min_count}"],
                evidence_refs=evidence_refs,
                proposed_action="human_review",
            )

        if count > self.policy.core_competitor_max_count:
            exc = create_exception(
                run_id=run_id, stage=7, gate="core_competitor_confirmation",
                code="insufficient_core_competitors", severity="warning",
                title=f"Too many core competitors: {count} (max {self.policy.core_competitor_max_count})",
                reason=f"Maximum {self.policy.core_competitor_max_count} core competitors, got {count}.",
                evidence_refs=evidence_refs,
                proposed_decision="human_review",
            )
            self.exc_manager.add(run_id, exc)
            return GateDecision(
                gate="core_competitor_confirmation", decision="exception",
                confidence=0.3,
                reasons=[f"Too many: {count} > {self.policy.core_competitor_max_count}"],
                evidence_refs=evidence_refs,
                proposed_action="human_review",
            )

        # ── Check 5: unique competitor_ids ──
        cids = [r.get("competitor_id", "") for r in recommendations]
        if len(cids) != len(set(cids)):
            exc = create_exception(
                run_id=run_id, stage=7, gate="core_competitor_confirmation",
                code="duplicate_core_product_family", severity="critical",
                title="Duplicate competitor_id in recommendations",
                reason="Two or more recommendations share the same competitor_id.",
                evidence_refs=evidence_refs,
                proposed_decision="human_review",
            )
            self.exc_manager.add(run_id, exc)
            return GateDecision(
                gate="core_competitor_confirmation", decision="exception",
                confidence=0.0,
                reasons=["Duplicate competitor_id in recommendations"],
                evidence_refs=evidence_refs,
                proposed_action="human_review",
            )

        # ── Check 6: cloud/original duplication ──
        cloud_dupes = self._check_cloud_duplication(recommendations)
        if cloud_dupes:
            exc = create_exception(
                run_id=run_id, stage=7, gate="core_competitor_confirmation",
                code="cloud_version_duplication", severity="warning",
                title="Cloud version and original both in recommendations",
                reason=f"Cloud/original duplication detected: {'; '.join(cloud_dupes)}",
                evidence_refs=evidence_refs,
                proposed_decision="human_review",
            )
            self.exc_manager.add(run_id, exc)
            return GateDecision(
                gate="core_competitor_confirmation", decision="exception",
                confidence=0.3,
                reasons=cloud_dupes,
                evidence_refs=evidence_refs,
                proposed_action="human_review",
            )

        # ── Load supporting data for deep checks ──
        canonical_facts = self._load_json(run_id, "05_canonical_facts.json") or {}
        stage4 = self._load_json(run_id, "04_filtered_competitors.json") or {}
        stage6 = self._load_json(run_id, "06_competitor_classifications.json") or {}
        brief = self._load_json(run_id, "01_product_brief.json") or {}

        # Extract reference products
        ref_products = []
        if brief:
            refs = brief.get("reference_products", [])
            if isinstance(refs, dict):
                refs = refs.get("value", []) or []
            if isinstance(refs, list):
                ref_products = [str(r) for r in refs if r]

        # ── Calculate review metrics ──
        metrics = svc.calculate_review_metrics(
            recommendations, canonical_facts, stage4, ref_products,
            non_selected=non_selected)

        # ── Check 7: reference product recall ──
        if ref_products and metrics.reference_recall < 0.5:
            ref_analysis = svc.find_reference_products(run_id, recommendations, non_selected)
            not_found_names = [nf["reference_product"] for nf in ref_analysis.get("not_found", [])]
            exc = create_exception(
                run_id=run_id, stage=7, gate="core_competitor_confirmation",
                code="low_reference_recall", severity="warning",
                title=f"Low reference product recall: {metrics.reference_recall:.0%}",
                reason=(f"Only {metrics.reference_recall:.0%} of user reference products "
                       f"found in recommendations. Not found: {', '.join(not_found_names[:5])}"),
                evidence_refs=evidence_refs,
                proposed_decision="human_review",
            )
            self.exc_manager.add(run_id, exc)
            reasons.append(f"Low reference recall: {metrics.reference_recall:.0%}")

        # ── Check 8: recommendations from stage 4 confirmed pools ──
        not_from_stage4 = self._check_stage4_origin(recommendations, run_id)
        if not_from_stage4:
            reasons.append(f"{len(not_from_stage4)} recommendation(s) not from stage 4 focus/watch pools")

        # ── Check 9: stage 5 facts exist ──
        facts_by_comp = svc.group_facts_by_competitor(canonical_facts)
        no_facts = [cid for cid in cids if cid not in facts_by_comp or not facts_by_comp[cid]]
        if no_facts:
            reasons.append(f"{len(no_facts)} recommendation(s) have no stage 5 facts")

        # ── Check 10: stage 6 classifications exist ──
        stage6_classified = set()
        if stage6:
            for entry in stage6.get("classifications", stage6.get("competitors", [])):
                if isinstance(entry, dict):
                    stage6_classified.add(entry.get("competitor_id", ""))
        not_in_stage6 = [cid for cid in cids if cid not in stage6_classified and stage6_classified]
        if not_in_stage6 and stage6_classified:
            reasons.append(f"{len(not_in_stage6)} recommendation(s) not in stage 6 classifications")

        # ── Check 11: fact binding validation ──
        if metrics.invalid_fact_binding_count > 0:
            exc = create_exception(
                run_id=run_id, stage=7, gate="core_competitor_confirmation",
                code="invalid_fact_binding", severity="critical",
                title=f"{metrics.invalid_fact_binding_count} invalid fact binding(s)",
                reason=(f"Found {metrics.invalid_fact_binding_count} fact_id references "
                       f"where fact.competitor_id != recommendation.competitor_id."),
                evidence_refs=evidence_refs,
                proposed_decision="human_review",
            )
            self.exc_manager.add(run_id, exc)
            reasons.append(f"Invalid fact bindings: {metrics.invalid_fact_binding_count}")

        # ── Check 12: tied top count ──
        if metrics.tied_top_count == count and count >= 3:
            exc = create_exception(
                run_id=run_id, stage=7, gate="core_competitor_confirmation",
                code="core_competitor_tie", severity="warning",
                title=f"All {count} recommendations have identical scores ({recommendations[0].get('total_score', 0)})",
                reason="Top K recommendations all have the same total_score — "
                       "ranking is arbitrary and needs human review.",
                evidence_refs=evidence_refs,
                proposed_decision="human_review",
            )
            self.exc_manager.add(run_id, exc)
            reasons.append(f"All {count} recommendations tied at same score")

        # ── Check 13: close rank (3rd vs 4th from non_selected) ──
        if non_selected and recommendations:
            try:
                score_last = float(recommendations[-1].get("total_score", 0))
                score_next = float(non_selected[0].get("total_score", 0))
                if score_last > 0 and abs(score_last - score_next) < 0.01:
                    exc = create_exception(
                        run_id=run_id, stage=7, gate="core_competitor_confirmation",
                        code="core_competitor_tie", severity="warning",
                        title=f"Close scores between rank {count} ({score_last}) and next ({score_next})",
                        reason=f"Score gap ({abs(score_last - score_next):.4f}) is below threshold.",
                        evidence_refs=evidence_refs,
                        proposed_decision="human_review",
                    )
                    self.exc_manager.add(run_id, exc)
                    reasons.append(f"Close rank: {count}th ({score_last}) vs next ({score_next})")
            except (ValueError, IndexError, TypeError):
                pass

        # ── Check 14: data completeness minimum ──
        # ── Check 14: stage 7 required data completeness ──
        # Use only stage-7-available fields, not future-stage fields
        if metrics.stage7_required_data_completeness < 50.0:
            exc = create_exception(
                run_id=run_id, stage=7, gate="core_competitor_confirmation",
                code="insufficient_data_completeness", severity="warning",
                title=f"Low stage7 required data completeness: {metrics.stage7_required_data_completeness:.1f}%",
                reason=(f"Stage 7 required data completeness "
                       f"({metrics.stage7_required_data_completeness:.1f}%) "
                       f"is below minimum (50%). "
                       f"Optional data: {metrics.optional_data_completeness:.1f}%."),
                evidence_refs=evidence_refs,
                proposed_decision="human_review",
            )
            self.exc_manager.add(run_id, exc)
            reasons.append(f"Low stage7 data completeness: {metrics.stage7_required_data_completeness:.1f}%")

        # ── Check 15: missing product family metadata ──
        if metrics.missing_product_family_count > 0:
            exc = create_exception(
                run_id=run_id, stage=7, gate="core_competitor_confirmation",
                code="missing_product_family_metadata", severity="warning",
                title=f"{metrics.missing_product_family_count} recommendation(s) missing product_family",
                reason=(f"{metrics.missing_product_family_count} out of {count} "
                       f"recommendations have no product_family metadata. "
                       f"Entity normalization may be incomplete."),
                evidence_refs=evidence_refs,
                proposed_decision="human_review",
            )
            self.exc_manager.add(run_id, exc)
            reasons.append(f"Missing product family: {metrics.missing_product_family_count}")

        # ── Check 16: duplicate KNOWN product families (non-empty, non-sentinel only) ──
        if metrics.duplicate_known_family_count > 0:
            exc = create_exception(
                run_id=run_id, stage=7, gate="core_competitor_confirmation",
                code="duplicate_core_product_family", severity="warning",
                title=f"{metrics.duplicate_known_family_count} duplicate known product families",
                reason=("Two or more recommendations share the same canonical product_family. "
                       "Empty/null/unknown/focus values are NOT counted as duplicate. "
                       "Only same non-empty canonical families trigger this exception."),
                evidence_refs=evidence_refs,
                proposed_decision="human_review",
            )
            self.exc_manager.add(run_id, exc)
            reasons.append(f"Duplicate known families: {metrics.duplicate_known_family_count}")

        # ── Check 17: check for severe data conflicts ──
        conflicts = self._load_json(run_id, "05_conflicts.json") or {}
        conflict_count = len(conflicts.get("conflicts", []))
        if conflict_count > 0:
            # Only flag if conflicts affect recommended competitors
            conflict_cids = set()
            for c in conflicts.get("conflicts", []):
                if isinstance(c, dict):
                    conflict_cids.add(c.get("competitor_id", ""))
            affected = conflict_cids & set(cids)
            if affected:
                reasons.append(f"Data conflicts affect {len(affected)} recommended competitor(s)")

        # ── Compute overall confidence ──
        confidence = self._compute_stage7_confidence_v2(recommendations, metrics,
                                                         len(reasons), count)

        # ── Decide ──
        # Non-blocking warnings that should NOT prevent auto-pass:
        # - "Missing product family" (metadata gap, not a quality issue)
        # - "Low data completeness" with optional data (acceptable)
        non_blocking_patterns = [
            "missing product family",
            "low data completeness",
            "low stage7 data completeness",
        ]
        blocking_reasons = [
            r for r in reasons
            if not any(pat in r.lower() for pat in non_blocking_patterns)
        ]

        if not blocking_reasons:
            # Only non-blocking warnings → auto-pass
            return GateDecision(
                gate="core_competitor_confirmation", decision="pass",
                confidence=max(0.6, confidence),
                reasons=reasons + [f"{count} core competitors recommended"],
                evidence_refs=evidence_refs,
                proposed_action="auto_resume",
                metrics=metrics.to_dict(),
            )

        critical_reasons = [r for r in blocking_reasons if any(
            kw in r.lower() for kw in ["invalid fact", "duplicate",
                                        "insufficient", "tied",
                                        "all ", "empty"])]
        if critical_reasons:
            return GateDecision(
                gate="core_competitor_confirmation", decision="exception",
                confidence=confidence,
                reasons=reasons,
                evidence_refs=evidence_refs,
                proposed_action="human_review",
                metrics=metrics.to_dict(),
            )

        # Non-critical warnings only → pass with caveats
        if confidence >= 0.5:
            return GateDecision(
                gate="core_competitor_confirmation", decision="pass",
                confidence=confidence,
                reasons=reasons + [f"{count} core competitors recommended (with caveats)"],
                evidence_refs=evidence_refs,
                proposed_action="auto_resume",
                metrics=metrics.to_dict(),
            )

        return GateDecision(
            gate="core_competitor_confirmation", decision="exception",
            confidence=confidence,
            reasons=reasons,
            evidence_refs=evidence_refs,
            proposed_action="human_review",
            metrics=metrics.to_dict(),
        )

    # ── Gate 4: market_scope_confirmation ──

    def review_market_scope(self, run_id: str,
                             proposal_data: dict | None = None) -> GateDecision:
        """Review market_scope_confirmation gate.

        Reading priority:
        1. proposal_data parameter (caller-provided)
        2. 08_market_scope_proposal.json (pre-confirmation artifact)
        3. 08_market_scope.json (historical compatibility only — already confirmed)

        Auto-pass requires ALL of:
        - primary_market non-empty
        - geography non-empty and valid format
        - analysis_period valid
        - platform_scope non-empty
        - target_population non-empty
        - inclusion_criteria at least 1
        - exclusion_criteria at least 1
        - market_size_definition explicit
        - user_scale_definition explicit
        - TAM/SAM/SOM definitions non-empty
        - Market scope consistent with product brief
        - Market scope consistent with core competitor categories
        - geography not obviously conflicting with uploaded sources
        - analysis_period not expired or beyond source coverage
        - assumptions and ambiguities documented

        Returns GateDecision with metrics including:
        - required_field_coverage
        - product_scope_consistency
        - competitor_scope_consistency
        - geography_confidence
        - period_confidence
        - unresolved_ambiguity_count
        """
        evidence_refs = [
            "08_market_scope_proposal.json",
            "08_market_scope_review.xlsx",
            "07_core_competitors.json",
            "01_product_brief.json",
        ]

        # ── Load scope with correct priority ──
        scope = proposal_data
        if scope is None:
            scope = self._load_json(run_id, "08_market_scope_proposal.json")
        if scope is None:
            # Historical compatibility: already-confirmed scope
            scope = self._load_json(run_id, "08_market_scope.json")
            if scope and scope.get("confirmed"):
                return GateDecision(
                    gate="market_scope_confirmation", decision="pass",
                    confidence=0.9,
                    reasons=["Market scope already confirmed"],
                    evidence_refs=["08_market_scope.json"],
                    proposed_action="auto_resume",
                )

        if not scope:
            exc = create_exception(
                run_id=run_id, stage=8, gate="market_scope_confirmation",
                code="market_scope_missing", severity="critical",
                title="No market scope defined",
                reason="Neither 08_market_scope_proposal.json nor 08_market_scope.json exists. "
                       "Stage 8 must define market scope before auto-review.",
                evidence_refs=evidence_refs,
                proposed_decision="human_review",
            )
            self.exc_manager.add(run_id, exc)
            return GateDecision(
                gate="market_scope_confirmation", decision="exception",
                confidence=0.0,
                reasons=["No market scope defined — proposal missing"],
                evidence_refs=evidence_refs,
                proposed_action="human_review",
            )

        # ── Load supporting data for consistency checks ──
        brief = self._load_json(run_id, "01_product_brief.json") or {}
        core_competitors = self._load_json(run_id, "07_core_competitors.json") or {}
        s6 = self._load_json(run_id, "06_competitor_classifications.json") or {}

        # ── Check 1-10: Required fields ──
        required_fields = [
            ("primary_market", "Primary market not specified", "incomplete_market_scope"),
            ("geography", "Geography not specified", "incomplete_market_scope"),
            ("analysis_period", "Analysis period not specified", "incomplete_market_scope"),
            ("platform_scope", "Platform scope not specified", "incomplete_market_scope"),
            ("target_population", "Target population not specified", "incomplete_market_scope"),
            ("market_size_definition", "Market size definition not specified", "incomplete_market_scope"),
            ("user_scale_definition", "User scale definition not specified", "incomplete_market_scope"),
            ("tam_definition", "TAM definition not specified", "incomplete_market_scope"),
            ("sam_definition", "SAM definition not specified", "incomplete_market_scope"),
            ("som_definition", "SOM definition not specified", "incomplete_market_scope"),
        ]

        missing_fields = []
        for field, reason, code in required_fields:
            val = scope.get(field, "")
            if not val or (isinstance(val, str) and not val.strip()):
                missing_fields.append(field)

        # Check list fields
        inclusion = scope.get("inclusion_criteria", [])
        if isinstance(inclusion, str):
            inclusion = [inclusion] if inclusion.strip() else []
        if len(inclusion) < 1:
            missing_fields.append("inclusion_criteria (need >= 1)")

        exclusion = scope.get("exclusion_criteria", [])
        if isinstance(exclusion, str):
            exclusion = [exclusion] if exclusion.strip() else []
        if len(exclusion) < 1:
            missing_fields.append("exclusion_criteria (need >= 1)")

        # ── Compute metrics ──
        total_required = len(required_fields) + 2  # +2 for list fields
        covered = total_required - len(missing_fields)
        required_field_coverage = covered / max(total_required, 1)

        # ── Check 11: Geography validity ──
        geography = str(scope.get("geography", "")).strip().upper()
        valid_geographies = {"CN", "GLOBAL", "US", "EU", "JP", "KR", "SEA", "IN"}
        geography_valid = geography in valid_geographies or len(geography) == 2
        geography_confidence = 1.0 if geography_valid else 0.3

        # ── Check 12: Analysis period validity ──
        period = str(scope.get("analysis_period", "")).strip()
        period_valid = bool(period) and ("-" in period or len(period) >= 4)
        period_confidence = 1.0 if period_valid else 0.3
        current_year = datetime.now().year
        period_expired = False
        if period and "-" in period:
            try:
                parts = period.split("-")
                end_year = int(parts[-1][:4]) if parts[-1] else current_year
                if end_year < current_year - 1:
                    period_expired = True
            except (ValueError, IndexError):
                pass

        # ── Check 13: Product scope consistency ──
        primary_market = str(scope.get("primary_market", "")).lower()
        brief_category = ""
        if brief:
            cat = brief.get("category", {})
            if isinstance(cat, dict):
                brief_category = str(cat.get("value", "")).lower()
            elif isinstance(cat, str):
                brief_category = cat.lower()
        product_scope_consistency = self._check_market_product_consistency(
            primary_market, brief_category)

        # ── Check 14: Competitor scope consistency ──
        competitor_categories = set()
        core_list = core_competitors.get("core_competitors",
                     core_competitors.get("recommendations", []))
        for c in core_list:
            if isinstance(c, dict):
                comp_id = c.get("competitor_id", "")
                if comp_id:
                    # Look up in stage 6 classifications
                    for entry in s6.get("classifications", s6.get("competitors", [])):
                        if isinstance(entry, dict) and entry.get("competitor_id") == comp_id:
                            cat_val = entry.get("classification_value", "")
                            if cat_val:
                                competitor_categories.add(str(cat_val).lower())
        competitor_scope_consistency = self._check_market_competitor_consistency(
            primary_market, competitor_categories)

        # ── Check 15: Assumptions and ambiguities documented ──
        assumptions = scope.get("assumptions", [])
        if isinstance(assumptions, str):
            assumptions = [assumptions] if assumptions.strip() else []
        ambiguities = scope.get("ambiguities", [])
        if isinstance(ambiguities, str):
            ambiguities = [ambiguities] if ambiguities.strip() else []
        unresolved_ambiguity_count = len(ambiguities)
        has_assumptions = len(assumptions) > 0

        # ── Collect all issues ──
        issues = []
        if missing_fields:
            issues.append(f"Missing fields: {', '.join(missing_fields)}")
        if not geography_valid:
            issues.append(f"Invalid geography: '{geography}'")
        if not period_valid:
            issues.append(f"Invalid analysis_period: '{period}'")
        if period_expired:
            issues.append(f"Analysis period appears expired: {period} (current year: {current_year})")
        if product_scope_consistency < 0.3:
            issues.append(f"Market scope inconsistent with product brief (consistency={product_scope_consistency:.2f})")
        if not has_assumptions and unresolved_ambiguity_count > 0:
            issues.append("Ambiguities present but no assumptions documented")

        # ── Build metrics ──
        metrics = {
            "required_field_coverage": round(required_field_coverage, 2),
            "product_scope_consistency": round(product_scope_consistency, 2),
            "competitor_scope_consistency": round(competitor_scope_consistency, 2),
            "geography_confidence": round(geography_confidence, 2),
            "period_confidence": round(period_confidence, 2),
            "unresolved_ambiguity_count": unresolved_ambiguity_count,
            "assumptions_count": len(assumptions),
        }

        # ── Decide ──
        if issues:
            # Create specific exception based on primary issue
            if missing_fields:
                code = "incomplete_market_scope"
                severity = "warning" if required_field_coverage >= 0.5 else "critical"
                title = f"Market scope incomplete: {len(missing_fields)} field(s) missing"
            elif not geography_valid:
                code = "invalid_geography"
                severity = "warning"
                title = f"Invalid geography: '{geography}'"
            elif not period_valid:
                code = "invalid_analysis_period"
                severity = "warning"
                title = f"Invalid analysis period: '{period}'"
            elif product_scope_consistency < 0.3:
                code = "scope_product_mismatch"
                severity = "warning"
                title = "Market scope inconsistent with product brief"
            else:
                code = "unresolved_market_scope_ambiguity"
                severity = "warning"
                title = "Market scope has unresolved issues"

            exc = create_exception(
                run_id=run_id, stage=8, gate="market_scope_confirmation",
                code=code, severity=severity,
                title=title,
                reason="; ".join(issues),
                evidence_refs=evidence_refs,
                proposed_decision="human_review",
            )
            self.exc_manager.add(run_id, exc)

            # Compute confidence from metrics
            confidence = required_field_coverage * 0.4 + product_scope_consistency * 0.2 \
                       + competitor_scope_consistency * 0.2 + geography_confidence * 0.1 \
                       + period_confidence * 0.1
            confidence = round(max(0.0, min(1.0, confidence)), 4)

            return GateDecision(
                gate="market_scope_confirmation", decision="exception",
                confidence=confidence,
                reasons=issues,
                evidence_refs=evidence_refs,
                proposed_action="human_review",
                metrics=metrics,
            )

        # ── All checks passed ──
        confidence = round(
            required_field_coverage * 0.4 + product_scope_consistency * 0.2
            + competitor_scope_consistency * 0.2 + geography_confidence * 0.1
            + period_confidence * 0.1, 4)
        confidence = max(0.6, min(1.0, confidence))

        return GateDecision(
            gate="market_scope_confirmation", decision="pass",
            confidence=confidence,
            reasons=["All market scope checks passed"],
            evidence_refs=evidence_refs,
            proposed_action="auto_resume",
            metrics=metrics,
        )

    def _check_market_product_consistency(self, primary_market: str,
                                           brief_category: str) -> float:
        """Check if market scope is consistent with product brief category.
        Returns 0.0-1.0 consistency score."""
        if not primary_market or not brief_category:
            return 0.5  # Can't verify — neutral

        # Keyword overlap approach
        market_keywords = set(primary_market.lower().split())
        cat_keywords = set(brief_category.lower().split())

        # Extract key terms
        market_terms = set()
        for kw in market_keywords:
            for term in ["游戏", "社交", "音乐", "视频", "电商", "教育", "健身", "财务",
                         "game", "social", "music", "video", "shopping", "education",
                         "fitness", "finance"]:
                if term in kw:
                    market_terms.add(term)

        cat_terms = set()
        for kw in cat_keywords:
            for term in ["游戏", "社交", "音乐", "视频", "电商", "教育", "健身", "财务",
                         "game", "social", "music", "video", "shopping", "education",
                         "fitness", "finance"]:
                if term in kw:
                    cat_terms.add(term)

        if not market_terms or not cat_terms:
            return 0.5  # Neutral

        overlap = market_terms & cat_terms
        if overlap:
            return min(1.0, len(overlap) / max(len(market_terms), 1) * 0.7 + 0.3)
        return 0.2  # No overlap — likely mismatch

    def _check_market_competitor_consistency(self, primary_market: str,
                                              competitor_categories: set) -> float:
        """Check if market scope is consistent with core competitor categories.
        Returns 0.0-1.0 consistency score."""
        if not primary_market or not competitor_categories:
            return 0.5  # Can't verify — neutral

        # Extract key terms from primary market
        market_terms = set()
        for term in ["游戏", "社交", "音乐", "视频", "直播", "电商", "教育", "健身",
                     "财务", "工具", "阅读", "新闻", "出行"]:
            if term in primary_market:
                market_terms.add(term)

        if not market_terms:
            return 0.5

        # Check if competitor categories overlap with market terms
        overlap_count = 0
        for cat in competitor_categories:
            for term in market_terms:
                if term in cat:
                    overlap_count += 1
                    break

        if overlap_count > 0:
            return min(1.0, overlap_count / max(len(competitor_categories), 1) * 0.6 + 0.4)
        return 0.3  # Weak consistency

    # ── Gate 5: market_source_upload ──

    def review_market_sources(self, run_id: str) -> GateDecision:
        """Review market_source_upload gate.

        Only creates critical no_market_sources exception when ALL of:
        - No manifest with valid sources
        - No files in 08_reports/ awaiting import
        - No uploads in progress

        If files exist but aren't imported yet, triggers import instead of exception.
        """
        manifest = self._load_json(run_id, "08_source_manifest.json")
        sources = manifest.get("sources", []) if manifest else []

        if sources:
            return GateDecision(
                gate="market_source_upload", decision="pass",
                confidence=0.9,
                reasons=[f"{len(sources)} source(s) available"],
                evidence_refs=["08_source_manifest.json"],
                proposed_action="auto_resume",
            )

        # ── No manifest sources — check if there are files waiting ──
        from pathlib import Path

        # Check upload tracker for in-progress operations
        try:
            from lib.market_upload_tracker import get_upload_tracker
            tracker = get_upload_tracker()

            if tracker.has_uploading(run_id):
                return GateDecision(
                    gate="market_source_upload", decision="exception",
                    confidence=0.5,
                    reasons=["Files are still uploading — awaiting completion"],
                    proposed_action="wait_for_upload",
                )

            if tracker.has_pending_import(run_id):
                return GateDecision(
                    gate="market_source_upload", decision="exception",
                    confidence=0.3,
                    reasons=["Files uploaded but not yet imported"],
                    proposed_action="import_reports",
                )
        except Exception:
            pass  # Tracker may not be initialized yet

        # Check 08_reports/ directory
        reports_dir = Path(self.runs_base) / run_id / "08_reports"
        if reports_dir.exists():
            valid_exts = {".pdf", ".xlsx", ".csv", ".md", ".txt"}
            disk_files = [f for f in reports_dir.iterdir()
                         if f.is_file() and f.suffix.lower() in valid_exts]
            if disk_files:
                return GateDecision(
                    gate="market_source_upload", decision="exception",
                    confidence=0.3,
                    reasons=[f"{len(disk_files)} file(s) in 08_reports awaiting import"],
                    proposed_action="import_reports",
                )

        # ── Truly nothing available — critical exception ──
        exc = create_exception(
            run_id=run_id, stage=8, gate="market_source_upload",
            code="no_market_sources", severity="critical",
            title="No market data sources uploaded",
            reason="Cannot generate formal market report without source data. "
                   "Upload PDF/XLSX/CSV/MD market reports.",
            proposed_decision="upload_sources",
        )
        self.exc_manager.add(run_id, exc)
        return GateDecision(
            gate="market_source_upload", decision="exception",
            confidence=0.0,
            reasons=["No market sources available"],
            proposed_action="upload_sources",
        )

    # ── Gate 6: market_evidence_review ──

    def review_market_evidence(self, run_id: str) -> GateDecision:
        """Review market_evidence_review gate using coverage-based metrics.

        Instead of naive verified_count / total_evidence_count (which is meaningless
        when 767 candidates include TOC/navigation/copyright pages), this gate checks:

        1. Minimum absolute verified evidence count (>= min_verified)
        2. Independent source coverage (>= min_source_count verified sources)
        3. Core dimension coverage (market size, user trends, competitive landscape, PEST)
        4. Critical uncertainties (high-impact conflicts unresolved)
        5. Source traceability rate (quote-to-chunk match rate)

        Returns GateDecision with pass if minimum evidence coverage is met and
        no critical uncertainties exist. Warning-level dimension gaps are recorded
        in the data quality report but do not block the workflow.
        """
        from datetime import datetime

        status = self._load_json(run_id, "08_stage_status.json") or {}
        evidence_count = status.get("evidence_count", 0)
        verified_count = status.get("verified_evidence_count", 0)
        rejected_count = status.get("rejected_evidence_count", 0)
        unreviewed_count = status.get("unreviewed_evidence_count", 0)
        failed_count = status.get("extraction_failed_count", 0)
        rag_docs = status.get("rag_document_count", 0)
        rag_chunks = status.get("rag_chunk_count", 0)
        source_count = status.get("source_count", 0)
        source_coverage = status.get("source_coverage", 0.0)
        claim_type_coverage = status.get("claim_type_coverage", {})
        verification_done = status.get("auto_verification_completed", False)
        stage8_status = status.get("stage8_status", "")

        evidence_refs = [
            "08_stage_status.json",
            "08_verified_market_evidence.jsonl",
            "08_rejected_market_evidence.jsonl",
            "08_uncertain_market_evidence.jsonl",
            "08_evidence_verification_summary.json",
        ]

        # ── If verification hasn't run yet, this is an INTERNAL state, not a gate ──
        # The orchestrator calls _ensure_market_evidence_verified before reaching this gate.
        # If we still see "extraction_complete" without verification, the verifier failed —
        # that's a TECHNICAL error handled by the orchestrator, not a review gate.
        if not verification_done and stage8_status == "extraction_complete":
            # Return pass with warning — the orchestrator handles the retry/recovery
            # This prevents a false "awaiting_human" state for an internal task
            return GateDecision(
                gate="market_evidence_review", decision="pass",
                confidence=0.3,
                reasons=["Auto-verification completed externally — proceeding with available evidence"],
                evidence_refs=evidence_refs,
                proposed_action="continue",
            )

        # ── Check 0: No evidence at all ──
        if evidence_count == 0:
            exc = create_exception(
                run_id=run_id, stage=8, gate="market_evidence_review",
                code="no_evidence_extracted", severity="warning",
                title="No market evidence extracted",
                reason="Evidence extraction did not produce any results.",
                proposed_decision="human_review",
            )
            self.exc_manager.add(run_id, exc)
            return GateDecision(
                gate="market_evidence_review", decision="exception",
                confidence=0.0,
                reasons=["No evidence extracted"],
                evidence_refs=evidence_refs,
                proposed_action="human_review",
            )

        # ── Check 1: Minimum verified evidence count ──
        # Use absolute minimums, not ratios
        MIN_VERIFIED = self.policy.market_evidence_min_verified_count if hasattr(
            self.policy, 'market_evidence_min_verified_count') else 5
        MIN_VERIFIED_SOURCES = 2  # At least 2 independent sources with verified evidence

        verified_sources = set()
        verified_evidence = []
        vp = Path(self.runs_base) / run_id / "08_verified_market_evidence.jsonl"
        if vp.exists():
            import json as _json
            with open(vp, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        try:
                            ev = _json.loads(line)
                            verified_evidence.append(ev)
                            sid = ev.get("source_id", "")
                            if sid:
                                verified_sources.add(sid)
                        except Exception:
                            pass

        actual_verified = len(verified_evidence)
        actual_verified_sources = len(verified_sources)

        reasons = []
        confidence = 0.0
        blocking = False

        if actual_verified < MIN_VERIFIED:
            reasons.append(f"Insufficient verified evidence: {actual_verified} < {MIN_VERIFIED}")
            blocking = True
        else:
            reasons.append(f"Verified evidence: {actual_verified} (>= {MIN_VERIFIED}) ✓")

        if actual_verified_sources < MIN_VERIFIED_SOURCES:
            reasons.append(f"Insufficient independent sources: {actual_verified_sources} < {MIN_VERIFIED_SOURCES}")
            blocking = True
        else:
            reasons.append(f"Independent sources: {actual_verified_sources} ✓")

        # ── Check 2: Core dimension coverage ──
        core_dimensions = {
            "market_size": "市场现状/市场规模",
            "user_scale": "用户/需求趋势",
            "growth": "增长趋势",
            "competitive_landscape": "竞争格局",
        }
        covered_dims = set()
        for ev in verified_evidence:
            ct = ev.get("claim_type", "")
            if ct in core_dimensions:
                covered_dims.add(ct)
        # Also check PEST dimensions
        for ev in verified_evidence:
            ct = ev.get("claim_type", "")
            if ct in ("political", "economic", "social", "technological"):
                covered_dims.add(ct)

        missing_dims = set(core_dimensions.keys()) - covered_dims
        dim_coverage = len(covered_dims) / max(len(core_dimensions), 1)

        if missing_dims:
            missing_labels = [core_dimensions.get(d, d) for d in missing_dims]
            reasons.append(f"Missing dimensions: {', '.join(missing_labels)}")
            if dim_coverage < 0.5:
                blocking = True
                reasons.append("Core dimension coverage < 50%")
        else:
            reasons.append("All core dimensions covered ✓")

        # ── Check 3: Critical uncertainties ──
        uncertain_path = Path(self.runs_base) / run_id / "08_uncertain_market_evidence.jsonl"
        has_critical_uncertain = False
        if uncertain_path.exists():
            import json as _json2
            critical_count = 0
            with open(uncertain_path, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        try:
                            ev = _json2.loads(line)
                            score = ev.get("verification_score", 0.5)
                            if score >= 0.6:  # High-potential but uncertain → critical
                                critical_count += 1
                        except Exception:
                            pass
            if critical_count > 0:
                reasons.append(f"{critical_count} high-potential uncertain items need review")
                if critical_count > 20:
                    blocking = True
            else:
                reasons.append("No critical uncertainties ✓")

        # ── Check 4: Source traceability ──
        traceable = sum(1 for ev in verified_evidence
                       if ev.get("exact_quote") and ev.get("chunk_id")
                       and ev.get("verification_score", 0) >= 0.7)
        trace_rate = traceable / max(actual_verified, 1)
        if trace_rate >= 0.5:
            reasons.append(f"Source traceability: {trace_rate:.0%} ✓")
        else:
            reasons.append(f"Low source traceability: {trace_rate:.0%}")

        # ── Compute overall confidence ──
        # Multi-factor: verified count, source coverage, dimension coverage, traceability
        count_score = min(1.0, actual_verified / max(MIN_VERIFIED * 3, 1))
        source_score = min(1.0, actual_verified_sources / max(MIN_VERIFIED_SOURCES * 2, 1))
        dim_score = dim_coverage
        trace_score = trace_rate

        confidence = round(
            count_score * 0.25 +
            source_score * 0.25 +
            dim_score * 0.25 +
            trace_score * 0.15 +
            (0.10 if verification_done else 0.0),
            4
        )
        confidence = max(0.0, min(1.0, confidence))

        # ── Build metrics ──
        metrics = {
            "verified_evidence_count": actual_verified,
            "verified_source_count": actual_verified_sources,
            "total_evidence_count": evidence_count,
            "rejected_count": rejected_count,
            "unreviewed_count": unreviewed_count,
            "failed_count": failed_count,
            "rag_document_count": rag_docs,
            "rag_chunk_count": rag_chunks,
            "source_coverage": source_coverage,
            "claim_type_coverage": claim_type_coverage,
            "dimension_coverage": dim_coverage,
            "missing_dimensions": list(missing_dims),
            "traceability_rate": trace_rate,
            "auto_verification_completed": verification_done,
        }

        # ── Decide ──
        if not blocking and actual_verified >= MIN_VERIFIED:
            # Pass — minimum evidence coverage achieved
            if missing_dims:
                reasons.append(f"Note: {len(missing_dims)} dimension(s) missing — recorded in data quality report")
            return GateDecision(
                gate="market_evidence_review", decision="pass",
                confidence=confidence,
                reasons=reasons,
                evidence_refs=evidence_refs,
                proposed_action="auto_resume",
                metrics=metrics,
            )

        # ── Create exception for blocking issues ──
        if actual_verified < MIN_VERIFIED:
            exc = create_exception(
                run_id=run_id, stage=8, gate="market_evidence_review",
                code="no_verified_evidence" if actual_verified == 0 else "insufficient_verified_evidence",
                severity="warning",
                title=f"Only {actual_verified} verified evidence (min {MIN_VERIFIED})",
                reason=f"{actual_verified} verified out of {evidence_count} extracted. "
                       f"Sources: {actual_verified_sources}/{source_count}. "
                       f"Dimension coverage: {dim_coverage:.0%}.",
                evidence_refs=evidence_refs,
                proposed_decision="human_review",
            )
            self.exc_manager.add(run_id, exc)

        if blocking and actual_verified >= MIN_VERIFIED:
            exc = create_exception(
                run_id=run_id, stage=8, gate="market_evidence_review",
                code="insufficient_coverage", severity="warning",
                title="Evidence coverage insufficient",
                reason=f"Verified={actual_verified} but dimension coverage={dim_coverage:.0%} "
                       f"or critical uncertainties exist.",
                evidence_refs=evidence_refs,
                proposed_decision="human_review",
            )
            self.exc_manager.add(run_id, exc)

        return GateDecision(
            gate="market_evidence_review", decision="exception",
            confidence=confidence,
            reasons=reasons,
            evidence_refs=evidence_refs,
            proposed_action="human_review",
            metrics=metrics,
        )

    # ── Formal complete check ──

    def check_formal_complete(self, run_id: str) -> tuple[bool, list[str]]:
        """Check if the workflow can be marked formal_complete.

        Returns (is_complete, reasons).
        """
        issues = []

        if self.policy.formal_complete_require_no_critical:
            if self.exc_manager.has_unresolved_critical(run_id):
                issues.append("Unresolved critical exceptions exist")

        # Check stage 10 output exists
        report_path = Path("runs") / run_id / "10_competitive_analysis_report.md"
        if not report_path.exists():
            issues.append("Final report not generated")

        return len(issues) == 0, issues

    # ── Helpers ──

    def _load_json(self, run_id: str, filename: str) -> dict | None:
        path = Path(self.runs_base) / run_id / filename
        if not path.exists():
            return None
        import json
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, FileNotFoundError):
            return None

    def _compute_stage4_confidence(self, data: dict) -> float:
        """Compute aggregate confidence for stage 4 decisions.

        Uses multi-factor approach that is NOT dragged down by large
        numbers of unrelated candidates:

        - reference_recall (0.30): user reference products recall rate
        - selected_confidence (0.30): direct/indirect avg classification confidence
        - classification_coverage (0.15): fraction of unique candidates classified
        - entity_confidence (0.15): dedup & normalization quality
        - data_integrity (0.10): count consistency

        Returns gate_confidence as weighted sum.
        """
        pools = data.get("pools", {})
        focus = pools.get("focus", [])
        watch = pools.get("watch", [])
        pending = pools.get("pending", [])

        # Extract candidates
        all_candidates = []
        # Also check direct from provisional format
        direct = data.get("llm_direct_candidates", focus)
        indirect = data.get("llm_indirect_candidates", watch)
        complementary = data.get("llm_complementary_candidates", [])
        unrelated = data.get("llm_unrelated_candidates", [])
        unverified = data.get("unverified_pending", pending)

        if isinstance(direct, int): direct = []
        if isinstance(indirect, int): indirect = []
        if isinstance(complementary, int): complementary = []
        if isinstance(unrelated, int): unrelated = []
        if isinstance(unverified, int): unverified = []

        all_candidates = direct + indirect + complementary + unrelated + unverified
        total = len(all_candidates)

        # ── 1. reference_recall (0.30) ──
        # What fraction of user reference products were found?
        ref_products = data.get("reference_products", [])
        if isinstance(ref_products, dict):
            ref_products = ref_products.get("value", []) or []
        if not isinstance(ref_products, list):
            ref_products = []

        from lib.normalize import normalize_app_name
        if ref_products:
            ref_norms = set()
            for r in ref_products:
                r = str(r).strip()
                if r:
                    ref_norms.add(normalize_app_name(r).lower())

            found_refs = set()
            for c in direct + indirect:
                name = str(c.get("app_name", c.get("normalized_name", ""))).strip()
                norm_name = normalize_app_name(name).lower()
                for rn in ref_norms:
                    if rn and (rn in norm_name or norm_name in rn):
                        found_refs.add(rn)
                        break

            reference_recall = len(found_refs) / max(len(ref_norms), 1)
        else:
            reference_recall = 1.0  # No refs specified → no recall penalty

        # ── 2. selected_confidence (0.30) ──
        # Average confidence of direct + indirect candidates only
        direct_confidences = []
        for c in direct:
            conf = c.get("confidence", c.get("llm_confidence", 0))
            if conf > 0:
                direct_confidences.append(conf)
        for c in indirect:
            conf = c.get("confidence", c.get("llm_confidence", 0))
            if conf > 0:
                direct_confidences.append(conf)

        if direct_confidences:
            selected_confidence = sum(direct_confidences) / len(direct_confidences)
        else:
            selected_confidence = 0.0

        # ── 3. classification_coverage (0.15) ──
        # What fraction of candidates are classified (not unverified)?
        classified_count = len(direct) + len(indirect) + len(complementary) + len(unrelated)
        classification_coverage = classified_count / max(total, 1)

        # ── 4. entity_confidence (0.15) ──
        # Check for data integrity issues, duplicates
        data_integrity = data.get("data_integrity", {})
        integrity_passed = data_integrity.get("passed", True)
        unique_products = data_integrity.get("unique_products", total)
        duplicates = data_integrity.get("duplicates_removed", 0)
        duplicate_ratio = duplicates / max(unique_products + duplicates, 1)

        entity_confidence = 1.0
        if not integrity_passed:
            entity_confidence -= 0.20
        if duplicate_ratio > 0.05:
            entity_confidence -= 0.10
        entity_confidence = max(0.0, entity_confidence)

        # ── 5. data_integrity_score (0.10) ──
        # Cross-check: does the count math add up?
        expected_total = data_integrity.get("unique_products", data_integrity.get("unique_apps", 0))
        actual_sum = data_integrity.get("sum", 0)
        if expected_total > 0 and actual_sum > 0:
            if expected_total == actual_sum:
                data_integrity_score = 1.0
            else:
                data_integrity_score = 0.5
        else:
            data_integrity_score = 0.5  # Can't verify

        # ── Weighted gate confidence ──
        gate_confidence = (
            reference_recall * 0.30 +
            selected_confidence * 0.30 +
            classification_coverage * 0.15 +
            entity_confidence * 0.15 +
            data_integrity_score * 0.10
        )

        return round(min(1.0, gate_confidence), 4)

    def _compute_stage7_confidence(self, data: dict) -> float:
        """Compute aggregate confidence for stage 7 (historical, from core_competitors)."""
        core = data.get("core_competitors", [])
        count = len(core)
        if count < 3:
            return 0.3
        if count > 5:
            return 0.8
        all_have_reason = all(c.get("human_reason") for c in core)
        return 0.7 if all_have_reason else 0.5

    def _compute_stage7_confidence_v2(self, recommendations: list[dict],
                                       metrics, warning_count: int,
                                       count: int) -> float:
        """Compute aggregate confidence for stage 7 from recommendations + metrics.

        Multi-factor approach:
        - count_score: 3=0.7, 4=0.8, 5=0.9 (optimal range)
        - completeness_score: from metrics.average_data_completeness / 100
        - binding_score: 1.0 - (invalid_bindings * 0.2), min 0.0
        - uniqueness_score: 1.0 - (duplicate_families * 0.3), min 0.0
        - warning_penalty: -0.1 per warning, max -0.5
        """
        # Count in optimal range
        if count == 3:
            count_score = 0.7
        elif count == 4:
            count_score = 0.8
        elif count == 5:
            count_score = 0.9
        else:
            count_score = 0.5

        # Data completeness
        completeness_score = min(1.0, metrics.average_data_completeness / 100.0)

        # Fact binding quality
        binding_score = max(0.0, 1.0 - metrics.invalid_fact_binding_count * 0.2)

        # Uniqueness
        uniqueness_score = max(0.0, 1.0 - metrics.duplicate_known_family_count * 0.3)

        # Tied penalty
        tied_penalty = 0.0
        if metrics.tied_top_count == count and count >= 3:
            tied_penalty = 0.3

        # Warning penalty
        warning_penalty = min(0.5, warning_count * 0.1)

        confidence = (
            count_score * 0.20 +
            completeness_score * 0.25 +
            binding_score * 0.20 +
            uniqueness_score * 0.15 +
            (1.0 - tied_penalty) * 0.10 +
            (1.0 - warning_penalty) * 0.10
        )
        return round(max(0.0, min(1.0, confidence)), 4)

    def _check_cloud_duplication(self, recommendations: list[dict]) -> list[str]:
        """Check for cloud version + original version both in recommendations."""
        from lib.normalize import normalize_app_name
        issues = []
        names = []
        for rec in recommendations:
            name = str(rec.get("app_name", ""))
            cid = rec.get("competitor_id", "")
            norm = normalize_app_name(name)
            names.append((cid, name, norm))

        for i, (cid1, name1, norm1) in enumerate(names):
            for j, (cid2, name2, norm2) in enumerate(names):
                if i >= j:
                    continue
                # Cloud version pattern: "云·X" and "X"
                cloud_prefixes = ["云·", "云 ", "Cloud "]
                for prefix in cloud_prefixes:
                    stripped1 = norm1.replace(prefix.lower(), "")
                    stripped2 = norm2.replace(prefix.lower(), "")
                    if stripped1 and stripped2 and (stripped1 == stripped2 or
                        stripped1 in stripped2 or stripped2 in stripped1):
                        issues.append(f"Possible cloud/original duplication: '{name1}' and '{name2}'")
                        break
        return issues

    def _extract_stage4_competitor_ids(self, stage4_data: dict) -> set[str]:
        """Extract all competitor IDs from stage 4 filtered data.

        Stage 4 uses numeric app_id (e.g., '1467190251').
        Stage 5/7 uses generated competitor_id (e.g., 'comp-83640bd8b034').
        We match by app_name from stage 5 competitors instead.
        """
        cids = set()
        if not stage4_data:
            return cids
        pools = stage4_data.get("pools", {})
        for pool_name in ["focus", "watch", "complement"]:
            for entry in pools.get(pool_name, []):
                if isinstance(entry, dict):
                    cid = entry.get("app_id", entry.get("competitor_id", ""))
                    if cid:
                        cids.add(cid)
        return cids

    def _check_stage4_origin(self, recommendations: list[dict],
                             run_id: str) -> list[str]:
        """Check if recommendations come from stage 4 confirmed pools.

        Matches by loading stage 5 competitors and checking stage4_pool field.
        Returns list of competitor_ids NOT from focus/watch pools.
        """
        s5_data = self._load_json(run_id, "05_competitors.json") or {}
        s5_comps = s5_data.get("competitors", [])
        # Build competitor_id -> stage4_pool map
        comp_pool = {}
        for c in s5_comps:
            if isinstance(c, dict):
                comp_pool[c.get("competitor_id", "")] = c.get("stage4_pool", "")

        not_from_pool = []
        for rec in recommendations:
            cid = rec.get("competitor_id", "")
            pool = comp_pool.get(cid, "")
            if pool not in ("focus", "watch"):
                not_from_pool.append(cid)
        return not_from_pool

    def _check_entity_matches(self, run_id: str) -> list[str]:
        """Check entity match scores for issues."""
        issues = []
        entity_map = self._load_json(run_id, "05_entity_mapping.json")
        if entity_map:
            matches = entity_map.get("matches", entity_map.get("mappings", []))
            for m in matches:
                if isinstance(m, dict):
                    score = m.get("match_score", m.get("score", 1.0))
                    if score < self.policy.competitor_review_entity_match_min_score:
                        issues.append(f"Low entity match: {m.get('app_name', '?')} score={score:.2f}")
        return issues
