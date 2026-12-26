"""Stdlib-only client executed inside the --network none container."""

import http.client
import json
import os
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
    # http.client only speaks HTTP, so no file: or custom URL scheme can be opened.
    conn = http.client.HTTPConnection("127.0.0.1", 8080, timeout=15)
    try:
        conn.request(
            "POST",
            "/v1/analyze",
            body=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        resp = conn.getresponse()
        if resp.status != 200:
            raise SystemExit(f"analyze returned HTTP {resp.status}")
        res = json.loads(resp.read())
    finally:
        conn.close()
    # The smoke script copies the expected result into the container's /tmp tmpfs.
    expected_path = os.path.join(os.sep, "tmp", "expected-syn-001.json")
    with open(expected_path, encoding="utf-8") as fh:
        exp = json.load(fh)
    assert res["document_id"] == exp["document_id"], "document hash differs"
    assert res["summary"] == exp["summary"], (res["summary"], exp["summary"])
    print("offline analyze OK", res["summary"])


if __name__ == "__main__":
    main()
