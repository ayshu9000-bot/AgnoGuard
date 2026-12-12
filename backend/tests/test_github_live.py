"""Real GitHub download (needs internet). Run with: pytest -m network"""

import pytest

from .conftest import wait_ready

pytestmark = pytest.mark.network


ASSESS = {"checks": ["api", "security"], "ownerEmail": "owner@example.com"}


def test_register_public_repo(client):
    r = client.post("/api/v1/products/github", json={"repositoryUrl": "https://github.com/octocat/Hello-World", **ASSESS})
    assert r.status_code == 201, r.text
    product = wait_ready(client, r.json()["id"], timeout=90)
    # This repository holds only a README: the download works, and the user is told there is no code to test.
    assert product["status"] == "failed" and "No code files were found in the repository" in product["statusDetail"], product
    assert product["repositoryUrl"] == "https://github.com/octocat/Hello-World"
    assert product["discovery"]["fileCount"] >= 1


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("https://github.com/dharshini-dev/US-Driver-License-extractor", "empty"),  # no commits pushed
        ("https://github.com/octocat/Hello-World/tree/no-such-branch", "Branches: master"),
    ],
)
def test_clear_errors(client, url, message):
    r = client.post("/api/v1/products/github", json={"repositoryUrl": url, **ASSESS})
    product = wait_ready(client, r.json()["id"], timeout=60)
    assert product["status"] == "failed"
    assert message in product["statusDetail"], product["statusDetail"]


def test_link_to_a_folder_analyses_that_folder(client):
    # octocat/Spoon-Knife has only root files; linking the branch root still works and keeps the ref.
    r = client.post("/api/v1/products/github", json={"repositoryUrl": "github.com/octocat/Spoon-Knife/tree/main", **ASSESS})
    assert r.status_code == 201, r.text
    product = wait_ready(client, r.json()["id"], timeout=90)
    assert product["status"] == "ready", product


def test_missing_repo_reports_clearly(client):
    r = client.post("/api/v1/products/github", json={"repositoryUrl": "https://github.com/octocat/this-repo-does-not-exist-agnoguard", **ASSESS})
    product = wait_ready(client, r.json()["id"], timeout=60)
    assert product["status"] == "failed"
    assert "not found" in product["statusDetail"].lower()
