from decimal import Decimal
import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Product, Supplier, SupplierOffer
from app.scripts.seed_sample_data import PROD_CHAIR_UUID, seed_data


def _create_and_confirm_request(
    client: TestClient,
    *,
    item_name: str = "Ergonomic Office Chair",
    category: str | None = "Office Furniture",
    quantity: int = 50,
    max_unit_price: float | None = 8000.0,
    total_budget: float | None = None,
    delivery_location: str = "Hyderabad",
    delivery_deadline_days: int = 7,
    priority_focus: str = "price",
    brand_preference: str | None = None,
    minimum_supplier_rating: float | None = None,
    specifications: dict | None = None,
    supplier_preferences: str | None = None,
) -> str:
    """Helper to create a conversation, populate requirements via PUT, and confirm via POST."""
    res_create = client.post("/api/v1/conversations", json={"title": "Module 3 Test Session"})
    assert res_create.status_code == 201
    conv_id = res_create.json()["id"]

    payload = {
        "item_name": item_name,
        "category": category,
        "quantity": quantity,
        "max_unit_price": max_unit_price,
        "total_budget": total_budget,
        "currency": "INR",
        "delivery_location": delivery_location,
        "delivery_deadline_days": delivery_deadline_days,
        "priority_focus": priority_focus,
        "brand_preference": brand_preference,
        "minimum_supplier_rating": minimum_supplier_rating,
        "specifications": specifications or {},
        "supplier_preferences": supplier_preferences,
    }
    res_put = client.put(f"/api/v1/conversations/{conv_id}/requirements", json=payload)
    assert res_put.status_code == 200
    assert res_put.json()["procurement_request"]["status"] == "PENDING_CONFIRMATION"

    res_conf = client.post(f"/api/v1/conversations/{conv_id}/confirm")
    assert res_conf.status_code == 200
    assert res_conf.json()["procurement_request"]["status"] == "CONFIRMED"
    return conv_id


def test_eligible_offers_and_decimal_total_calculation(client: TestClient, db_session: Session):
    """
    Scenario 1: Verify eligible offers satisfy all constraints and calculate Decimal-safe INR totals.
    """
    seed_data(db_session)
    conv_id = _create_and_confirm_request(
        client,
        quantity=50,
        max_unit_price=8000.0,
        delivery_location="Hyderabad",
        delivery_deadline_days=7,
        priority_focus="price",
    )

    res = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    )
    assert res.status_code == 200
    data = res.json()

    assert data["total_candidates_evaluated"] == 6
    assert data["eligible_count"] == 2
    assert data["partially_eligible_count"] == 3
    assert data["ineligible_count"] == 1
    assert data["is_stale"] is False
    assert data["user_decision"] == "PENDING"

    winner = data["recommended_offer"]
    assert winner is not None
    assert winner["supplier_name"] == "Apex Office Solutions (Sample)"
    assert winner["eligibility_status"] == "ELIGIBLE"
    assert winner["is_eligible"] is True
    assert winner["rank"] == 1
    assert winner["is_recommended"] is True
    assert Decimal(str(winner["unit_price"])) == Decimal("6500.00")
    assert Decimal(str(winner["total_price"])) == Decimal("325000.00")
    assert winner["score_breakdown"] is not None

    evals_by_name = {e["supplier_name"]: e for e in data["candidate_evaluations"]}
    runner_up = evals_by_name["Bharat Ergonomics Pvt Ltd (Sample)"]
    assert runner_up["eligibility_status"] == "ELIGIBLE"
    assert runner_up["is_eligible"] is True
    assert runner_up["rank"] == 2
    assert runner_up["is_recommended"] is False
    assert Decimal(str(runner_up["unit_price"])) == Decimal("7200.00")
    assert Decimal(str(runner_up["total_price"])) == Decimal("360000.00")


def test_over_unit_price_and_over_total_budget_excluded(client: TestClient, db_session: Session):
    """
    Scenario 2: Verify offers exceeding max_unit_price or total_budget fail with explicit reasons
    and never receive a rank or score_breakdown.
    """
    seed_data(db_session)
    conv_id = _create_and_confirm_request(
        client,
        quantity=50,
        max_unit_price=8000.0,
        delivery_location="Hyderabad",
        delivery_deadline_days=7,
    )
    res = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    )
    assert res.status_code == 200
    evals = {e["supplier_name"]: e for e in res.json()["candidate_evaluations"]}

    royal = evals["Royal Comfort Systems (Sample - Over Budget)"]
    assert royal["is_eligible"] is False
    assert royal["rank"] is None
    assert royal["score_breakdown"] is None
    assert royal["is_recommended"] is False
    assert any("9,800.00" in r and "8,000.00" in r for r in royal["failure_reasons"])

    # Also test overall total_budget constraint (340,000 INR for 50 chairs -> Apex 325k passes, Bharat 360k fails)
    conv_budget = _create_and_confirm_request(
        client,
        quantity=50,
        max_unit_price=None,
        total_budget=340000.0,
        delivery_location="Hyderabad",
        delivery_deadline_days=7,
    )
    res_budget = client.post(
        f"/api/v1/conversations/{conv_budget}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    )
    assert res_budget.status_code == 200
    b_data = res_budget.json()
    assert b_data["eligible_count"] == 1
    b_evals = {e["supplier_name"]: e for e in b_data["candidate_evaluations"]}

    assert b_evals["Apex Office Solutions (Sample)"]["is_eligible"] is True
    assert b_evals["Apex Office Solutions (Sample)"]["rank"] == 1

    bharat = b_evals["Bharat Ergonomics Pvt Ltd (Sample)"]
    assert bharat["is_eligible"] is False
    assert bharat["eligibility_status"] == "PARTIALLY_ELIGIBLE"
    assert bharat["rank"] is None
    assert bharat["score_breakdown"] is None
    assert any("total budget cap" in r.lower() for r in bharat["failure_reasons"])


def test_insufficient_stock_partially_eligible_never_ranked(
    client: TestClient, db_session: Session
):
    """
    Scenario 3: Insufficient stock for full requested quantity is classified PARTIALLY_ELIGIBLE,
    never ranked or recommended, and enforces no multi-supplier order splitting.
    """
    seed_data(db_session)
    conv_id = _create_and_confirm_request(
        client,
        quantity=50,
        max_unit_price=8000.0,
        delivery_location="Hyderabad",
        delivery_deadline_days=7,
    )
    res = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    )
    evals = {e["supplier_name"]: e for e in res.json()["candidate_evaluations"]}

    quickseat = evals["QuickSeat Dynamics (Sample - Low Stock)"]
    assert quickseat["eligibility_status"] == "PARTIALLY_ELIGIBLE"
    assert quickseat["is_eligible"] is False
    assert quickseat["rank"] is None
    assert quickseat["score_breakdown"] is None
    assert quickseat["is_recommended"] is False
    assert any(
        "25 units available vs 50 required" in r and "order splitting" in r
        for r in quickseat["failure_reasons"]
    )


def test_inactive_supplier_ineligible_despite_lowest_price(
    client: TestClient, db_session: Session
):
    """
    Scenario 4: Inactive supplier (Heritage Woodcrafts at ₹5,000) is always INELIGIBLE
    and never recommended or ranked.
    """
    seed_data(db_session)
    conv_id = _create_and_confirm_request(
        client,
        quantity=50,
        max_unit_price=8000.0,
        delivery_location="Hyderabad",
        delivery_deadline_days=7,
        priority_focus="price",
    )
    res = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    )
    evals = {e["supplier_name"]: e for e in res.json()["candidate_evaluations"]}

    heritage = evals["Heritage Woodcrafts (Sample - Inactive)"]
    assert heritage["is_supplier_active"] is False
    assert heritage["eligibility_status"] == "INELIGIBLE"
    assert heritage["is_eligible"] is False
    assert heritage["rank"] is None
    assert heritage["score_breakdown"] is None
    assert heritage["is_recommended"] is False
    assert any("inactive" in r.lower() for r in heritage["failure_reasons"])


def test_unsupported_location_and_late_delivery_excluded(
    client: TestClient, db_session: Session
):
    """
    Scenario 5: Late delivery (Deccan Furniture Works: 14d > 7d) and unsupported delivery
    location fail with explicit reasons.
    """
    seed_data(db_session)
    conv_id = _create_and_confirm_request(
        client,
        quantity=50,
        max_unit_price=8000.0,
        delivery_location="Hyderabad",
        delivery_deadline_days=7,
    )
    res = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    )
    evals = {e["supplier_name"]: e for e in res.json()["candidate_evaluations"]}

    deccan = evals["Deccan Furniture Works (Sample - Late Delivery)"]
    assert deccan["is_eligible"] is False
    assert deccan["eligibility_status"] == "PARTIALLY_ELIGIBLE"
    assert deccan["rank"] is None
    assert deccan["score_breakdown"] is None
    assert any("14 days exceeds required deadline of 7 days" in r for r in deccan["failure_reasons"])

    # Location check: request delivery to Bengaluru -> only Bharat Ergonomics serves Bengaluru
    conv_blr = _create_and_confirm_request(
        client,
        quantity=50,
        max_unit_price=8000.0,
        delivery_location="Bengaluru",
        delivery_deadline_days=7,
    )
    res_blr = client.post(
        f"/api/v1/conversations/{conv_blr}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    )
    blr_data = res_blr.json()
    assert blr_data["eligible_count"] == 1
    assert blr_data["recommended_offer"]["supplier_name"] == "Bharat Ergonomics Pvt Ltd (Sample)"

    blr_evals = {e["supplier_name"]: e for e in blr_data["candidate_evaluations"]}
    apex_blr = blr_evals["Apex Office Solutions (Sample)"]
    assert apex_blr["eligibility_status"] == "INELIGIBLE"
    assert apex_blr["is_eligible"] is False
    assert any("not served" in r.lower() for r in apex_blr["failure_reasons"])


def test_priority_ranking_modes_and_repeatability(client: TestClient, db_session: Session):
    """
    Scenario 6: Multiple eligible offers rank deterministically according to selected priority
    (price, delivery_speed, quality, balanced) using weighted-composite ranking, and repeated
    evaluations produce identical results.
    """
    seed_data(db_session)

    # Add two additional active suppliers in Hyderabad with distinct price/speed/quality trade-offs
    s_fast = Supplier(
        name="SwiftExpress Seating",
        is_active=True,
        service_locations=["Hyderabad"],
        rating=Decimal("4.10"),
    )
    s_top_quality = Supplier(
        name="PremierCraft Seating",
        is_active=True,
        service_locations=["Hyderabad"],
        rating=Decimal("5.00"),
    )
    db_session.add_all([s_fast, s_top_quality])
    db_session.flush()

    db_session.add_all(
        [
            SupplierOffer(
                supplier_id=s_fast.id,
                product_id=PROD_CHAIR_UUID,
                unit_price=Decimal("7400.00"),
                available_stock=100,
                delivery_days=1,  # Fastest delivery (1 day)
            ),
            SupplierOffer(
                supplier_id=s_top_quality.id,
                product_id=PROD_CHAIR_UUID,
                unit_price=Decimal("7300.00"),
                available_stock=100,
                delivery_days=6,  # Highest rating (5.00)
            ),
        ]
    )
    db_session.commit()

    # 1. Price priority -> Apex Office Solutions (₹6,500) wins #1
    conv_price = _create_and_confirm_request(
        client, quantity=50, max_unit_price=8000.0, delivery_location="Hyderabad", delivery_deadline_days=7, priority_focus="price"
    )
    r_price_1 = client.post(
        f"/api/v1/conversations/{conv_price}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    ).json()
    r_price_2 = client.post(
        f"/api/v1/conversations/{conv_price}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    ).json()
    assert r_price_1["recommended_offer"]["supplier_name"] == "Apex Office Solutions (Sample)"
    # Verify exact repeatability across identical evaluations
    ranks_1 = [
        (e["supplier_name"], e["rank"], e["score_breakdown"]["composite_score"])
        for e in r_price_1["candidate_evaluations"]
        if e["is_eligible"]
    ]
    ranks_2 = [
        (e["supplier_name"], e["rank"], e["score_breakdown"]["composite_score"])
        for e in r_price_2["candidate_evaluations"]
        if e["is_eligible"]
    ]
    assert ranks_1 == ranks_2

    # 2. Delivery speed priority -> SwiftExpress Seating (1 day delivery) wins #1
    conv_speed = _create_and_confirm_request(
        client, quantity=50, max_unit_price=8000.0, delivery_location="Hyderabad", delivery_deadline_days=7, priority_focus="delivery_speed"
    )
    r_speed = client.post(
        f"/api/v1/conversations/{conv_speed}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    ).json()
    assert r_speed["recommended_offer"]["supplier_name"] == "SwiftExpress Seating"

    # 3. Quality priority -> Apex (4.80, ₹6500, 4d) vs PremierCraft (5.00, ₹7300, 6d)
    # Verify ranks follow descending composite_score monotonically
    conv_qual = _create_and_confirm_request(
        client, quantity=50, max_unit_price=8000.0, delivery_location="Hyderabad", delivery_deadline_days=7, priority_focus="quality"
    )
    r_qual = client.post(
        f"/api/v1/conversations/{conv_qual}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    ).json()
    qual_scores = [
        e["score_breakdown"]["composite_score"]
        for e in r_qual["candidate_evaluations"]
        if e["is_eligible"]
    ]
    assert qual_scores == sorted(qual_scores, reverse=True)


def test_equal_value_normalization_and_single_eligible_offer(
    client: TestClient, db_session: Session
):
    """
    Scenario 6b: Verify normalization when (a) only one offer is eligible, and
    (b) multiple eligible offers have identical unit prices and identical delivery days.
    """
    # Case A: Single eligible offer in Bengaluru
    seed_data(db_session)
    conv_single = _create_and_confirm_request(
        client,
        quantity=30,
        max_unit_price=8000.0,
        delivery_location="Bengaluru",
        delivery_deadline_days=7,
    )
    res_single = client.post(
        f"/api/v1/conversations/{conv_single}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    ).json()
    assert res_single["eligible_count"] == 1
    sole = res_single["recommended_offer"]
    assert sole["rank"] == 1
    assert sole["score_breakdown"]["price_score"] == 100.0
    assert sole["score_breakdown"]["delivery_score"] == 100.0

    # Case B: Two eligible suppliers in Chennai with identical unit_price and delivery_days
    s1 = Supplier(name="Alpha Equal Vendor", is_active=True, service_locations=["Chennai"], rating=Decimal("4.60"))
    s2 = Supplier(name="Beta Equal Vendor", is_active=True, service_locations=["Chennai"], rating=Decimal("4.20"))
    db_session.add_all([s1, s2])
    db_session.flush()
    db_session.add_all(
        [
            SupplierOffer(
                supplier_id=s1.id,
                product_id=PROD_CHAIR_UUID,
                unit_price=Decimal("7000.00"),
                available_stock=50,
                delivery_days=4,
            ),
            SupplierOffer(
                supplier_id=s2.id,
                product_id=PROD_CHAIR_UUID,
                unit_price=Decimal("7000.00"),
                available_stock=50,
                delivery_days=4,
            ),
        ]
    )
    db_session.commit()

    conv_eq = _create_and_confirm_request(
        client,
        quantity=40,
        max_unit_price=8000.0,
        delivery_location="Chennai",
        delivery_deadline_days=7,
    )
    res_eq = client.post(
        f"/api/v1/conversations/{conv_eq}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    ).json()
    assert res_eq["eligible_count"] == 2
    elig = [e for e in res_eq["candidate_evaluations"] if e["is_eligible"]]
    assert elig[0]["supplier_name"] == "Alpha Equal Vendor"
    assert elig[0]["score_breakdown"]["price_score"] == 100.0
    assert elig[0]["score_breakdown"]["delivery_score"] == 100.0
    assert elig[1]["score_breakdown"]["price_score"] == 100.0
    assert elig[1]["score_breakdown"]["delivery_score"] == 100.0


def test_high_rating_never_overrides_hard_constraint_failure(
    client: TestClient, db_session: Session
):
    """
    Scenario 7: QuickSeat Dynamics (highest rating 4.90, lowest active price ₹5,900, 2d delivery)
    violates stock constraint (25 < 50) and is never recommended even under 'quality' priority.
    """
    seed_data(db_session)
    conv_id = _create_and_confirm_request(
        client,
        quantity=50,
        max_unit_price=8000.0,
        delivery_location="Hyderabad",
        delivery_deadline_days=7,
        priority_focus="quality",
    )
    res = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    ).json()

    winner = res["recommended_offer"]
    assert winner["supplier_name"] == "Apex Office Solutions (Sample)"
    evals = {e["supplier_name"]: e for e in res["candidate_evaluations"]}
    assert evals["QuickSeat Dynamics (Sample - Low Stock)"]["rank"] is None
    assert evals["QuickSeat Dynamics (Sample - Low Stock)"]["is_recommended"] is False


def test_unrelated_product_and_unverified_specifications_rejected(
    client: TestClient, db_session: Session
):
    """
    Scenario 7b: Unrelated products sharing generic words ('Office Laptop') and unverified
    brand/specifications fail closed as INELIGIBLE.
    """
    seed_data(db_session)

    # 1. Generic word overlap ('Office') but wrong product ('Office Laptop')
    conv_laptop = _create_and_confirm_request(
        client,
        item_name="Office Laptop",
        category="Office Furniture",
        quantity=10,
        max_unit_price=80000.0,
        delivery_location="Hyderabad",
        delivery_deadline_days=7,
    )
    res_laptop = client.post(
        f"/api/v1/conversations/{conv_laptop}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    ).json()
    assert res_laptop["eligible_count"] == 0
    assert res_laptop["partially_eligible_count"] == 0
    assert res_laptop["ineligible_count"] == 6
    assert all(
        any("product mismatch" in r.lower() for r in e["failure_reasons"])
        for e in res_laptop["candidate_evaluations"]
    )

    # 2. Unverified specification ('material': 'Genuine Leather') fails closed
    conv_spec_fail = _create_and_confirm_request(
        client,
        item_name="Ergonomic Office Chair",
        quantity=20,
        max_unit_price=8000.0,
        delivery_location="Hyderabad",
        delivery_deadline_days=7,
        specifications={"material": "Genuine Leather"},
    )
    res_spec_fail = client.post(
        f"/api/v1/conversations/{conv_spec_fail}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    ).json()
    assert res_spec_fail["eligible_count"] == 0
    assert res_spec_fail["ineligible_count"] == 6
    assert all(
        any("specification mismatch" in r.lower() for r in e["failure_reasons"])
        for e in res_spec_fail["candidate_evaluations"]
    )

    # 3. Verified brand ('WorkPro') and verified specifications pass cleanly
    conv_spec_pass = _create_and_confirm_request(
        client,
        item_name="Ergonomic Office Chair",
        quantity=20,
        max_unit_price=8000.0,
        delivery_location="Hyderabad",
        delivery_deadline_days=7,
        brand_preference="WorkPro",
        specifications={"material": "Breathable Mesh", "lumbar_support": True, "warranty_years": 3},
    )
    res_spec_pass = client.post(
        f"/api/v1/conversations/{conv_spec_pass}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    ).json()
    assert res_spec_pass["eligible_count"] >= 2
    assert res_spec_pass["recommended_offer"] is not None


def test_unconfirmed_or_incomplete_requirements_rejected_400(
    client: TestClient, db_session: Session
):
    """
    Scenario 8: Missing or unconfirmed procurement requirements cannot be evaluated (HTTP 400).
    """
    seed_data(db_session)
    res_create = client.post("/api/v1/conversations", json={"title": "Unconfirmed Test"})
    conv_id = res_create.json()["id"]

    # 1. DRAFT state -> HTTP 400
    res_draft = client.post(f"/api/v1/conversations/{conv_id}/recommendations/evaluate")
    assert res_draft.status_code == 400

    # 2. Complete fields but PENDING_CONFIRMATION (not confirmed yet) -> HTTP 400
    client.put(
        f"/api/v1/conversations/{conv_id}/requirements",
        json={
            "item_name": "Ergonomic Office Chair",
            "quantity": 25,
            "max_unit_price": 8000.0,
            "delivery_location": "Hyderabad",
            "delivery_deadline_days": 7,
        },
    )
    res_pending = client.post(f"/api/v1/conversations/{conv_id}/recommendations/evaluate")
    assert res_pending.status_code == 400
    assert "confirmed" in res_pending.json()["detail"].lower()


def test_no_eligible_suppliers_returns_honest_empty_recommendation(
    client: TestClient, db_session: Session
):
    """
    Scenario 9: When zero suppliers satisfy hard constraints (e.g. delivery to Pune),
    eligible_count is 0, recommended_offer is None, and rationale explains why honestly.
    """
    seed_data(db_session)
    conv_id = _create_and_confirm_request(
        client,
        quantity=25,
        max_unit_price=8000.0,
        delivery_location="Pune",
        delivery_deadline_days=7,
    )
    res = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["eligible_count"] == 0
    assert data["recommended_offer_id"] is None
    assert data["recommended_offer"] is None
    assert "no eligible supplier found" in data["ranking_rationale"].lower()
    assert all(e["rank"] is None and not e["is_recommended"] for e in data["candidate_evaluations"])


def test_rationale_grounded_in_verified_supplier_facts_and_ollama_fallback(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
):
    """
    Scenarios 10 & 11: Explanations are grounded in verified supplier facts.
    When Ollama is unavailable or returns unverified/hallucinated claims, the engine falls
    back cleanly to deterministic rationale.
    """
    seed_data(db_session)
    conv_id = _create_and_confirm_request(
        client,
        quantity=50,
        max_unit_price=8000.0,
        delivery_location="Hyderabad",
        delivery_deadline_days=7,
    )

    orig_post = httpx.Client.post

    # Case A: Simulate Ollama connection failure -> falls back to deterministic
    def _mock_post_unreachable(self, url, *args, **kwargs):
        if "/api/chat" in str(url):
            raise httpx.ConnectError("Simulated Ollama connection refused")
        return orig_post(self, url, *args, **kwargs)

    monkeypatch.setattr(httpx.Client, "post", _mock_post_unreachable)
    res_offline = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/evaluate",
        json={"use_llm_explanation": True},
    )
    assert res_offline.status_code == 200
    d_offline = res_offline.json()
    assert d_offline["explanation_source"] == "deterministic"
    assert "Apex Office Solutions (Sample)" in d_offline["ranking_rationale"]
    assert "6,500.00" in d_offline["ranking_rationale"]
    assert "325,000.00" in d_offline["ranking_rationale"]

    # Case B: Simulate Ollama returning hallucinated price/supplier -> rejected by fact guard
    class _FakeHallucinatedResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "message": {
                    "content": "We recommend Heritage Woodcrafts (Sample - Inactive) at ₹1,000 per chair."
                }
            }

    def _mock_post_hallucinated(self, url, *args, **kwargs):
        if "/api/chat" in str(url):
            return _FakeHallucinatedResponse()
        return orig_post(self, url, *args, **kwargs)

    monkeypatch.setattr(httpx.Client, "post", _mock_post_hallucinated)
    res_halluc = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/evaluate",
        json={"use_llm_explanation": True},
    ).json()
    assert res_halluc["explanation_source"] == "deterministic"

    # Case C: Simulate Ollama returning accurately grounded narrative -> accepted as ollama_grounded
    class _FakeValidGroundedResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "message": {
                    "content": (
                        "Apex Office Solutions (Sample) is the top recommended supplier at ₹6,500.00 "
                        "per unit for a total order cost of ₹325,000.00, delivering within 4 days."
                    )
                }
            }

    def _mock_post_grounded(self, url, *args, **kwargs):
        if "/api/chat" in str(url):
            return _FakeValidGroundedResponse()
        return orig_post(self, url, *args, **kwargs)

    monkeypatch.setattr(httpx.Client, "post", _mock_post_grounded)
    res_grounded = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/evaluate",
        json={"use_llm_explanation": True},
    ).json()
    assert res_grounded["explanation_source"] == "ollama_grounded"
    assert "Apex Office Solutions (Sample)" in res_grounded["ranking_rationale"]
    assert "325,000.00" in res_grounded["ranking_rationale"]


def test_snapshot_persistence_staleness_and_historical_immutability(
    client: TestClient, db_session: Session
):
    """
    Scenario 12: Verify RecommendationSnapshot persists, loads on conversation detail,
    does not become stale when re-confirming identical requirements, becomes stale when
    requirements change or become unconfirmed, and remains immutable when catalog prices change.
    """
    seed_data(db_session)
    conv_id = _create_and_confirm_request(
        client,
        quantity=50,
        max_unit_price=8000.0,
        delivery_location="Hyderabad",
        delivery_deadline_days=7,
    )

    eval_res = client.post(
        f"/api/v1/conversations/{conv_id}/recommendations/evaluate",
        json={"use_llm_explanation": False},
    ).json()
    snap_id = eval_res["id"]
    assert eval_res["is_stale"] is False

    # 1. Verify GET /conversations/{id} includes latest_recommendation
    detail_res = client.get(f"/api/v1/conversations/{conv_id}").json()
    assert detail_res["latest_recommendation"] is not None
    assert detail_res["latest_recommendation"]["id"] == snap_id
    assert detail_res["latest_recommendation"]["is_stale"] is False

    # 2. Re-confirm identical requirements (updates confirmed_at timestamp without changing content)
    client.post(f"/api/v1/conversations/{conv_id}/confirm")
    latest_after_reconfirm = client.get(
        f"/api/v1/conversations/{conv_id}/recommendations/latest"
    ).json()
    assert latest_after_reconfirm["id"] == snap_id
    assert latest_after_reconfirm["is_stale"] is False

    # 3. Modify quantity from 50 to 60 -> status becomes PENDING_CONFIRMATION and snapshot is_stale=True
    client.put(
        f"/api/v1/conversations/{conv_id}/requirements",
        json={
            "item_name": "Ergonomic Office Chair",
            "category": "Office Furniture",
            "quantity": 60,
            "max_unit_price": 8000.0,
            "delivery_location": "Hyderabad",
            "delivery_deadline_days": 7,
            "priority_focus": "price",
        },
    )
    stale_unconfirmed = client.get(
        f"/api/v1/conversations/{conv_id}/recommendations/latest"
    ).json()
    assert stale_unconfirmed["is_stale"] is True
    assert "unconfirmed" in stale_unconfirmed["stale_reason"].lower()

    # 4. Confirm the changed requirements (quantity=60) without re-evaluating yet -> still stale!
    client.post(f"/api/v1/conversations/{conv_id}/confirm")
    stale_confirmed = client.get(
        f"/api/v1/conversations/{conv_id}/recommendations/latest"
    ).json()
    assert stale_confirmed["is_stale"] is True
    assert "changed" in stale_confirmed["stale_reason"].lower()

    # 5. Historical immutability: mutate live SupplierOffer price in DB and verify saved snapshot is untouched
    apex_offer = db_session.execute(
        select(SupplierOffer).join(Supplier).where(Supplier.name == "Apex Office Solutions (Sample)")
    ).scalar_one()
    apex_offer.unit_price = Decimal("9999.00")
    db_session.commit()

    persisted_snap = client.get(
        f"/api/v1/conversations/{conv_id}/recommendations/latest"
    ).json()
    assert Decimal(str(persisted_snap["recommended_offer"]["unit_price"])) == Decimal("6500.00")
    assert Decimal(str(persisted_snap["recommended_offer"]["total_price"])) == Decimal("325000.00")
