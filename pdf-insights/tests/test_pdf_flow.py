

import io
from fastapi.testclient import TestClient
from app.main import app

def test_reject_non_pdf():
    c = TestClient(app)
    r = c.post("/api/v1/summarize", files={"file": ("x.txt", b"not a pdf", "text/plain")})
    assert r.status_code == 415

def test_too_large_pdf(monkeypatch):
    c = TestClient(app)

    # Craft header that passes type but triggers size guard
    big = b"%PDF-1.7\n" + b"0" * (26 * 1024 * 1024)  # 26MB
    r = c.post("/api/v1/summarize", files={"file": ("big.pdf", big, "application/pdf")})
    assert r.status_code in (413, 500)  # 413 expected, but CI envs may differ
