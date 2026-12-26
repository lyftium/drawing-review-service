"""Stdlib-only client executed inside the --network none container."""

import json
import urllib.request
import uuid


def main() -> None:
    with open("/app/golden/images/syn-001.png", "rb") as fh:
        img = fh.read()
    boundary = uuid.uuid4().hex
    head = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="syn-001.png"\r\n'
        "Content-Type: image/png\r\n\r\n"
    ).encode()
    body = head + img + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        "http://127.0.0.1:8080/v1/analyze",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        res = json.load(resp)
    with open("/tmp/expected-syn-001.json", encoding="utf-8") as fh:
        exp = json.load(fh)
    assert res["document_id"] == exp["document_id"], "document hash differs"
    assert res["summary"] == exp["summary"], (res["summary"], exp["summary"])
    print("offline analyze OK", res["summary"])


if __name__ == "__main__":
    main()
