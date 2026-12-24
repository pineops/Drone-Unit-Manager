"""A NaN or Infinity literal in a JSON body is bad input: 422, never 500.

Browsers never send these (JSON.stringify writes null), but Python's JSON
parser accepts them, and the 422 reply echoed the value back, which JSON
cannot carry.
"""

import pytest


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_literal_in_a_body_is_a_422(client, admin_headers, literal):
    headers = {**admin_headers, "Content-Type": "application/json"}
    resp = client.post("/api/incidents", headers=headers, content=f'{{"title": {literal}}}')
    assert resp.status_code == 422, resp.text
    assert isinstance(resp.json()["detail"], list)


def test_ordinary_validation_errors_keep_their_shape(client, admin_headers):
    resp = client.post("/api/incidents", headers=admin_headers, json={"title": 5})
    assert resp.status_code == 422
    first = resp.json()["detail"][0]
    assert {"loc", "msg", "type"} <= set(first)
