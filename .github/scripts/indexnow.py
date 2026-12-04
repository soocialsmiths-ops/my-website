"""Tell IndexNow (Bing, Yandex, Seznam, Naver...) which pages changed in a production deploy.

Runs from .github/workflows/indexnow.yml after Vercel reports a successful Production
deployment. It diffs this deploy against the previous successful Production deploy and
submits the changed pages that are listed in sitemap.xml. If there is no earlier deploy
to compare with, it submits every sitemap URL.

Env: SHA (deployed commit), DEPLOY_ID, GH_TOKEN, GITHUB_REPOSITORY; DRY_RUN=1 prints only.
"""
import glob, json, os, re, subprocess, sys, time, urllib.request

HOST = "socialsmiths.in"
SITE = f"https://{HOST}"


def sh(*cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.strip()


def api(path):
    req = urllib.request.Request(
        f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/{path}",
        headers={"Authorization": f"Bearer {os.environ['GH_TOKEN']}", "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def previous_production_sha(deploy_id):
    for d in api("deployments?environment=Production&per_page=30"):
        if d["id"] >= deploy_id:
            continue
        if any(s["state"] == "success" for s in api(f"deployments/{d['id']}/statuses?per_page=10")):
            return d["sha"]
    return None


def sitemap_urls():
    return re.findall(r"<loc>([^<]+)</loc>", open("sitemap.xml", encoding="utf-8").read())


def page_url(path):
    if path == "index.html":
        return f"{SITE}/"
    if path.endswith("/index.html"):
        return f"{SITE}/{path[: -len('index.html')]}"
    return None


def main():
    sha, deploy_id = os.environ["SHA"], int(os.environ.get("DEPLOY_ID", "0") or 0)
    keys = [os.path.basename(p)[:-4] for p in glob.glob("*.txt") if re.fullmatch(r"[0-9a-f]{32}\.txt", os.path.basename(p))]
    if len(keys) != 1:
        sys.exit(f"expected exactly one IndexNow key file in the repo root, found {keys}")
    key = keys[0]
    allowed = sitemap_urls()

    prev = previous_production_sha(deploy_id) if deploy_id else os.environ.get("PREV_SHA")
    if prev:
        changed = sh("git", "diff", "--name-only", f"{prev}..{sha}").splitlines()
        urls = [u for u in (page_url(p) for p in changed) if u in allowed]
        if "sitemap.xml" in changed:  # new pages arrive with a sitemap change
            old = set(re.findall(r"<loc>([^<]+)</loc>", sh("git", "show", f"{prev}:sitemap.xml")))
            urls += [u for u in allowed if u not in old and u not in urls]
        print(f"comparing {prev[:7]}..{sha[:7]}: {len(changed)} files changed, {len(urls)} pages to submit")
    else:
        urls = allowed
        print(f"no earlier production deploy found: submitting all {len(urls)} sitemap URLs")

    for u in urls:
        print("  ", u)
    if not urls:
        print("nothing to submit")
        return
    if os.environ.get("DRY_RUN") == "1":
        print("dry run: not submitting")
        return

    # make sure the new version is being served before pinging
    for attempt in range(10):
        try:
            with urllib.request.urlopen(f"{SITE}/{key}.txt", timeout=20) as r:
                if r.status == 200 and r.read().decode().strip() == key:
                    break
        except Exception as e:
            print("key file not live yet:", e)
        time.sleep(15)
    else:
        sys.exit("key file never became reachable; not submitting")

    body = json.dumps({"host": HOST, "key": key, "keyLocation": f"{SITE}/{key}.txt", "urlList": urls}).encode()
    req = urllib.request.Request("https://api.indexnow.org/indexnow", data=body,
                                 headers={"Content-Type": "application/json; charset=utf-8"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            print("IndexNow response:", r.status)
    except urllib.error.HTTPError as e:
        sys.exit(f"IndexNow rejected the submission: {e.code} {e.read().decode()[:300]}")


if __name__ == "__main__":
    main()
