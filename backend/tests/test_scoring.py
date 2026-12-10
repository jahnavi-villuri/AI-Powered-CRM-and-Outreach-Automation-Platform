from backend.app.services.scoring_service import calculate_data_quality_score


def test_calculate_data_quality_score_high_success():
    result = calculate_data_quality_score(
        source_type="official_careers",
        has_contact_role=True,
        verification_status="deliverable",
        published_days_ago=1,
        has_description=True,
        has_salary=True,
        has_location=True,
    )

    assert result["score"] == 100
    assert result["band"] == "high"
    assert result["is_eligible"] is True
    assert result["scoring_version"] == "1.0.0"
    assert result["factor_breakdown"] == {
        "source_reliability": 25,
        "organization_association": 25,
        "contact_verification": 20,
        "data_freshness": 15,
        "completeness": 15,
    }


def test_calculate_data_quality_score_aggregator_is_lower():
    result = calculate_data_quality_score(
        source_type="unknown_aggregator",
        has_contact_role=False,
        verification_status="undeliverable",
        published_days_ago=30,
        has_description=False,
        has_salary=False,
        has_location=False,
    )

    assert result["score"] == 27
    assert result["band"] == "low"
    assert result["is_eligible"] is False
    assert result["factor_breakdown"]["source_reliability"] == 12
    assert result["factor_breakdown"]["completeness"] == 0


def test_calculate_data_quality_score_suppressed_is_not_eligible():
    result = calculate_data_quality_score(
        source_type="verified_portal",
        has_contact_role=True,
        verification_status="deliverable",
        published_days_ago=2,
        has_description=True,
        has_salary=True,
        has_location=True,
        is_suppressed=True,
    )

    assert result["score"] == 95
    assert result["band"] == "suppressed"
    assert result["is_eligible"] is False


def test_calculate_data_quality_score_catch_all_is_medium():
    result = calculate_data_quality_score(
        source_type="verified_portal",
        has_contact_role=True,
        verification_status="catch_all",
        published_days_ago=10,
        has_description=True,
        has_salary=False,
        has_location=True,
    )

    assert result["score"] == 76
    assert result["band"] == "medium"
