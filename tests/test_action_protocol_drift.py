from tools.action_protocol import NextActionKind, SuggestedActionName, suggested_to_next_kind


def test_suggested_action_names_are_mapped_or_intentionally_unmapped():
    mapped = {
        SuggestedActionName.RUN_DAILY_REPORTS_BACKFILL_REPORT,
        SuggestedActionName.RUN_DAILY_REPORTS_BACKFILL_STUB,
        SuggestedActionName.RUN_DAILY_REPORTS_BACKFILL_RECONSTRUCT,
    }
    unmapped_ok = {SuggestedActionName.CHECK_DAILY_REPORT_TIMERS}

    for a in mapped:
        assert suggested_to_next_kind(a) == NextActionKind.DAILY_REPORTS_BACKFILL
    for a in unmapped_ok:
        assert suggested_to_next_kind(a) is None

