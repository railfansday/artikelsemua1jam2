import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_NICHES = [
    "Blok seher dan bore up kit motor harian vs balap",
    "Roller CVT motor matic memilih gramasi untuk akselerasi dan top speed",
    "Kampas rem cakram organik vs sintered mana yang paling cocok untuk harian",
    "Shockbreaker belakang motor matic fungsi tabung dan pengaturan preload",
    "Perawatan v-belt dan mangkok ganda CVT agar tarikan halus bebas gredek",
]

NICHES_FILE = "niches.txt"
POSTED_FILE = "posted_niches.txt"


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


def get_next_niche() -> tuple[str | None, list[str], list[str]]:
    niches = load_lines(NICHES_FILE)
    if not niches and not os.path.exists(NICHES_FILE):
        niches = DEFAULT_NICHES.copy()
        save_lines(NICHES_FILE, niches)

    posted = load_lines(POSTED_FILE)
    posted_set = set(posted)

    remaining = [n for n in niches if n not in posted_set]
    if not remaining:
        return None, niches, posted

    return remaining[0], niches, posted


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


def generate_article_with_gemini(niche: str, api_key: str) -> tuple[str, str]:
    prompt = (
        f"Buatkan artikel blog informatif berbahasa Indonesia tentang spare part motor dengan topik: '{niche}'.\n"
        "Kembalikan HANYA JSON valid dengan format persis seperti ini (tanpa markdown ```json):\n"
        '{"title": "Judul Artikel Menarik & SEO", "content": "<p>Paragraf pembuka...</p><h2>Subjudul</h2><p>Isi...</p>"}'
    )

    url = (
        "[https://generativelanguage.googleapis.com/v1beta/models/](https://generativelanguage.googleapis.com/v1beta/models/)"
        f"gemini-2.5-flash:generateContent?key={urllib.parse.quote(api_key)}"
    )
    body = json.dumps(
        {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.7},
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    with urllib.request.urlopen(req, timeout=60) as resp:
        res_data = json.loads(resp.read().decode("utf-8"))

    raw_text = (
        res_data.get("candidates", [{}])[0]
        .get("content", {})
        .get("parts", [{}])[0]
        .get("text", "")
        .strip()
    )

    if raw_text.startswith("```"):
        lines = raw_text.splitlines()
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        raw_text = "\n".join(lines).strip()

    parsed = json.loads(raw_text)
    title = parsed["title"].strip()
    content = parsed["content"].strip()
    return title, content


def fallback_article(niche: str) -> tuple[str, str]:
    title = f"Panduan Lengkap {niche.capitalize()}"
    content = (
        f"<p>Memahami fungsi dan cara merawat <strong>{niche}</strong> sangat penting "
        f"agar performa motor tetap optimal, aman, dan awet untuk penggunaan harian maupun perjalanan jauh.</p>"
        f"<h2>Fungsi dan Karakteristik Utama</h2>"
        f"<p>Setiap komponen memiliki spesifikasi dan material yang berbeda. Pastikan ukuran, kecocokan tipe motor, "
        f"serta kebutuhan berkendara disesuaikan sebelum melakukan penggantian.</p>"
        f"<h2>Tips Perawatan dan Pemilihan</h2>"
        f"<p>Lakukan pemeriksaan rutin secara berkala, gunakan produk berkualitas sesuai rekomendasi, "
        f"dan perhatikan tanda-tanda keausan dini agar tidak merembet ke komponen lain.</p>"
    )
    return title, content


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

    gemini_api_key = require_env("GEMINI_API_KEY", optional=True)
    post_status = require_env("POST_STATUS", optional=True).upper() or "LIVE"
    labels_raw = require_env("POST_LABELS", optional=True)
    labels = [x.strip() for x in labels_raw.split(",") if x.strip()]

    niche, _, posted = get_next_niche()
    if not niche:
        print("Semua niche pada niches.txt sudah diposting.")
        return

    print(f"Memproses niche: {niche}")

    if gemini_api_key:
        try:
            title, content = generate_article_with_gemini(niche, gemini_api_key)
        except Exception as e:
            print(f"Peringatan Gemini gagal ({e}), memakai template fallback.")
            title, content = fallback_article(niche)
    else:
        title, content = fallback_article(niche)

    access_token = refresh_access_token(client_id, client_secret, refresh_token)
    is_draft = post_status == "DRAFT"
    result = publish_to_blogger(blog_id, access_token, title, content, labels, is_draft)

    posted.append(niche)
    save_lines(POSTED_FILE, posted)

    print("Berhasil diposting ke Blogger!")
    print("Post ID :", result.get("id"))
    print("Title   :", result.get("title"))
    print("URL     :", result.get("url", "(Draft - belum ada URL publik)"))


if __name__ == "__main__":
    main()
