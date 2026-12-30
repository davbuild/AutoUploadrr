from app import news_have
from app.news_have import Index


def test_a_title_takes_its_best_state_and_a_season_only_matches_itself():
    index: Index = {}
    news_have._add(index, "tv", 5, "library", 2)
    news_have._add(index, "tv", 5, "job", None)
    news_have._add(index, "movie", 9, "job")
    news_have._add(index, "movie", 9, "uploaded")
    assert news_have.state_of(index, "tv", 5, "Temporada 2") == "library"
    assert news_have.state_of(index, "tv", 5, "Temporada 3") == "job"            # the job covers the whole series
    assert news_have.state_of(index, "movie", 9) == "uploaded"
    assert news_have.state_of(index, "movie", 1) is None


def test_the_feed_is_marked_title_by_title():
    index: Index = {}
    news_have._add(index, "movie", 9, "library")
    days = [{"date": "2026-11-22", "groups": [{"platform": {}, "titles": [{"kind": "movie", "id": 9, "season": "", "title": "A"}, {"kind": "movie", "id": 10, "season": "", "title": "B"}]}]}]
    titles = news_have.mark(days, index)[0]["groups"][0]["titles"]
    assert [t["have"] for t in titles] == ["library", None]


def test_a_job_made_before_the_id_was_kept_matches_by_title_and_year():
    index: Index = {("title", news_have._norm("Romper el círculo (2024)")): [("job", None)]}
    assert news_have.state_of(index, "movie", 1, "", "Romper el círculo (2024)") == "job"
    assert news_have.state_of(index, "movie", 1, "", "Otra (2024)") is None
