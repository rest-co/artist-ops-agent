from app.scheduler import build_scheduler


def test_news_scheduler_runs_daily_at_kst_midnight(in_app_scheduler_enabled):
    scheduler = build_scheduler()
    job = scheduler.get_job("news-daily")

    assert job is not None
    fields = {field.name: str(field) for field in job.trigger.fields}
    assert fields["hour"] == "0"
    assert fields["minute"] == "0"
    assert fields["second"] == "0"
    assert str(job.trigger.timezone) == "Asia/Seoul"


def test_daily_jobs_catch_up_after_the_machine_wakes(in_app_scheduler_enabled):
    """절전이나 재부팅으로 예정 시각을 놓쳐도 그날 몫을 건너뛰지 않는다."""
    scheduler = build_scheduler()

    for job_id in ("news-daily", "youtube-daily"):
        job = scheduler.get_job(job_id)
        assert job is not None
        assert job.misfire_grace_time == 12 * 60 * 60
        assert job.coalesce is True
