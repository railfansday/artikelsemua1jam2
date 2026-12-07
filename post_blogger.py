import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

ARTICLES_DIR = "artikel"
POSTED_FILE = "posted_articles.txt"
SUPPORTED_EXTS = (".html", ".htm", ".md", ".txt")


def require_env(name: str, optional: bool = False) -> str:
    val = os.environ.get(name, "").strip()
    if not val and not optional:
        print(f"ERROR: Environment variable '{name}' belum diatur.")
        sys.exit(1)
    return val


def sanitize_blog_id(raw_blog_id: str) -> str:
    match = re.search(r"\d+", raw_blog_id)
    if not match:
        print(f"ERROR: Tidak ditemukan angka ID blog yang valid pada nilai: {raw_blog_id!r}")
        sys.exit(1)
    return match.group(0)


def load_lines(filepath: str) -> list[str]:
    if not os.path.exists(filepath):
        return []
    with open(filepath, "r", encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip()]


def save_lines(filepath: str, lines: list[str]) -> None:
    with open(filepath, "w", encoding="utf-8") as f:
        for line in lines:
            f.write(f"{line}\n")


def list_article_files(directory: str) -> list[str]:
    if not os.path.isdir(directory):
        return []
    files = []
    for root, _, filenames in os.walk(directory):
        for fname in sorted(filenames):
            if fname.lower().endswith(SUPPORTED_EXTS):
                rel_path = os.path.relpath(os.path.join(root, fname), ".").replace("\\", "/")
                files.append(rel_path)
    return sorted(files)


def parse_article_file(filepath: str) -> tuple[str, str]:
    with open(filepath, "r", encoding="utf-8", errors="replace") as f:
        raw = f.read().strip()

    fallback_title = os.path.splitext(os.path.basename(filepath))[0].replace("-", " ").replace("_", " ").strip().title()

    # Jika file HTML lengkap, coba ambil isi di dalam <body> dan judul dari <title> atau <h1>
    body_match = re.search(r"<body[^>]*>(.*?)</body>", raw, flags=re.DOTALL | re.IGNORECASE)
    content_html = body_match.group(1).strip() if body_match else raw

    title_match = re.search(r"<title[^>]*>(.*?)</title>", raw, flags=re.DOTALL | re.IGNORECASE)
    if not title_match:
        title_match = re.search(r"<h1[^>]*>(.*?)</h1>", content_html, flags=re.DOTALL | re.IGNORECASE)

    if title_match:
        clean_title = html.unescape(re.sub(r"<[^>]+>", "", title_match.group(1))).strip()
    else:
        first_line = next((line.strip() for line in raw.splitlines() if line.strip()), fallback_title)
        clean_title = html.unescape(re.sub(r"^[#*\-\s<>a-zA-Z0-9/\"=]+", "", first_line)).strip() or fallback_title

    # Jika file teks/markdown biasa (bukan HTML), ubah baris kosong menjadi paragraf <p>
    if "<p" not in content_html.lower() and "<div" not in content_html.lower():
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", content_html) if p.strip()]
        content_html = "\n".join(f"<p>{html.escape(p)}</p>" for p in paragraphs) or f"<p>{html.escape(content_html)}</p>"

    return clean_title, content_html


def refresh_access_token(client_id: str, client_secret: str, refresh_token: str) -> str:
    payload = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        "https://oauth2.googleapis.com/token",
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        print(f"ERROR Refresh Token ({e.code}): {err_body}")
        sys.exit(1)

    access_token = data.get("access_token")
    if not access_token:
        print(f"ERROR: Gagal mendapatkan access_token. Respons: {data}")
        sys.exit(1)
    return access_token


def publish_to_blogger(
    blog_id: str,
    access_token: str,
    title: str,
    html_content: str,
    labels: list[str],
    is_draft: bool,
) -> dict:
    clean_blog_id = sanitize_blog_id(blog_id)
    query = "?isDraft=true" if is_draft else ""
    url = f"https://www.googleapis.com/blogger/v3/blogs/{clean_blog_id}/posts{query}"

    payload = {
        "kind": "blogger#post",
        "title": title,
        "content": html_content,
    }
    if labels:
        payload["labels"] = labels

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        print(f"ERROR Blogger API ({e.code}): {err_body}")
        sys.exit(1)


def main() -> None:
    client_id = require_env("BLOGGER_CLIENT_ID")
    client_secret = require_env("BLOGGER_CLIENT_SECRET")
    refresh_token = require_env("BLOGGER_REFRESH_TOKEN")
    raw_blog_id = require_env("BLOG_ID")
    blog_id = sanitize_blog_id(raw_blog_id)

    post_status = require_env("POST_STATUS", optional=True).upper() or "LIVE"
    labels_raw = require_env("POST_LABELS", optional=True)
    labels = [x.strip() for x in labels_raw.split(",") if x.strip()]

    files = list_article_files(ARTICLES_DIR)
    if not files:
        print(f"Tidak ada file artikel ditemukan di folder '{ARTICLES_DIR}/'.")
        return

    posted = load_lines(POSTED_FILE)
    posted_set = set(posted)

    pending_files = [f for f in files if f not in posted_set]
    if not pending_files:
        print("Semua file di folder artikel sudah diposting ke Blogger.")
        return

    target_file = pending_files[0]
    print(f"Memproses file artikel: {target_file}")

    title, content = parse_article_file(target_file)
    access_token = refresh_access_token(client_id, client_secret, refresh_token)
    is_draft = post_status == "DRAFT"
    result = publish_to_blogger(blog_id, access_token, title, content, labels, is_draft)

    posted.append(target_file)
    save_lines(POSTED_FILE, posted)

    print("Berhasil diposting ke Blogger!")
    print("File    :", target_file)
    print("Post ID :", result.get("id"))
    print("Title   :", result.get("title"))
    print("URL     :", result.get("url", "(Draft - belum ada URL publik)"))


if __name__ == "__main__":
    main()
