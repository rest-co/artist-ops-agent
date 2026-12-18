from app.scheduler import build_scheduler


def test_youtube_scheduler_runs_both_formats_daily_at_two(in_app_scheduler_enabled):
    scheduler = build_scheduler()
    daily_job = scheduler.get_job("youtube-daily")

    assert daily_job is not None
    assert str(daily_job.trigger.fields[5]) == "2"
    assert str(daily_job.trigger.fields[6]) == "0"
    assert daily_job.max_instances == 1
