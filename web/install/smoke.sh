#!/usr/bin/env bash
# Build every image (web/install/images.json) for one platform and run them once, as the release
# gate asks (requirements S17.8.1, docs/test-plan.md): the server refuses a keyring it can't
# read; starts uninitialized, locked down as compose runs it, and alive to its health check;
# makes its key and first admin through the welcome's routes; stops cleanly, starts again
# locked, is unlocked with `keys unlock`, answers /healthz and a sign-in, reads an uploaded
# document as a running server does (its worker, in that worker's sandbox), and stops cleanly;
# the connector starts with no vault, its page's welcome makes one, it stops cleanly, starts
# again locked, is unlocked with its words, and stops cleanly; Courier starts locked and
# unpaired, listening on the one address it is given, pairs with the running server through the
# folder the two share, confirmed and unlocked by the server with no one handling a code, serves
# its page, is unlocked again after a restart, reports its status, and pairs again through the
# folder after an Unpair and a Pair, stopping cleanly each time (S19.4.2, S19.5).
#
#   web/install/smoke.sh                 the host's own platform
#   web/install/smoke.sh linux/arm64     under QEMU: docker run --privileged --rm \
#                                            tonistiigi/binfmt --install arm64   (once)
#
# Each image of web/install/images.json is tagged <name>:<version>-smoke (moolakata:0.2.0-smoke).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PLATFORM="${1:-}"
VERSION="$(cat "$ROOT/web/VERSION")"
TAG="$VERSION-smoke"
PF=()
[[ -n "$PLATFORM" ]] && PF=(--platform "$PLATFORM")
WORK="$(mktemp -d)"
cleanup() {
  docker rm -f mk-smoke mkc-smoke mkcr-smoke >/dev/null 2>&1 || true
  docker volume rm -f mkc-smoke mkcr-smoke mkpair-smoke >/dev/null 2>&1 || true
  docker network rm mk-smoke >/dev/null 2>&1 || true
  # The server's files belong to uid 10001: removed as root, inside a container.
  docker run --rm --user 0:0 -v "$WORK:/w" --entrypoint sh "moolakata:$TAG" -c 'rm -rf /w/*' >/dev/null 2>&1 || true
  rm -rf "$WORK"
}
trap cleanup EXIT

echo "== building for ${PLATFORM:-this host}"
# Every image of the one list (web/install/images.json), each from its Dockerfile with the
# repository's root as its context. SOURCE_COMMIT, when set (the release workflow's checkout),
# is one of the server's build id's inputs (S17.10.2).
mapfile -t BUILDS < <(python3 -c 'import json, sys
for i in json.load(open(sys.argv[1]))["images"]:
    print(i["name"], i["dockerfile"])' "$ROOT/web/install/images.json")
((${#BUILDS[@]})) || { echo "FAILED: web/install/images.json lists no image"; exit 1; }
for build in "${BUILDS[@]}"; do
  read -r name dockerfile <<<"$build"
  echo "   $name:$TAG from $dockerfile"
  docker buildx build "${PF[@]}" -q -f "$ROOT/$dockerfile" \
    --build-arg "SOURCE_COMMIT=${SOURCE_COMMIT:-}" -t "$name:$TAG" --load "$ROOT" >/dev/null
done

# The server and Courier share a network, as the compose files' courier network has them, with
# a fixed range so that Courier can be given its one address (S19.3.2), and IPv6 off (S13.5).
COURIER_IP=172.30.99.3
docker network rm mk-smoke >/dev/null 2>&1 || true
docker network create --ipv6=false --subnet 172.30.99.0/24 --ip-range 172.30.99.128/25 mk-smoke >/dev/null

mkdir -p "$WORK/data" "$WORK/backups"
chmod 777 "$WORK/data" "$WORK/backups"
cp "$ROOT/web/install/moolakata.toml" "$WORK/"
MOUNTS=(-v "$WORK/data:/var/lib/moolakata" -v "$WORK/backups:/var/backups/moolakata"
  -v "$WORK/moolakata.toml:/etc/moolakata.toml:ro")
LOCKED=(--read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true)
# The server's host-command socket (S13.6), on a tmpfs of its account as compose.yaml has it.
SOCK=(--tmpfs /run/moolakata:uid=10001,gid=10001,mode=0700)

URL=http://127.0.0.1:37399
JSON=(-H "Origin: $URL" -H 'Content-Type: application/json')
# Wait until /healthz answers with this status, at most this many seconds.
wait_for() {
  for i in $(seq 1 "$2"); do
    [[ "$(curl -s "$URL/healthz" || true)" == *"\"$1\""* ]] && return 0
    sleep 1
  done
  echo "FAILED: /healthz never answered $1"
  docker logs mk-smoke 2>&1 | tail -20
  exit 1
}
post() { curl -s -o /dev/null -w '%{http_code}' -X POST "${JSON[@]}" -d "$2" "$URL$1"; }

echo "== the server: a refused start, with a keyring it cannot read (exit 78)"
echo "not a keyring" > "$WORK/data/keyring"
set +e
docker run --rm "${PF[@]}" "${LOCKED[@]}" "${SOCK[@]}" "${MOUNTS[@]}" "moolakata:$TAG" >/dev/null 2>&1
[[ $? -eq 78 ]] || { echo "FAILED: expected exit 78"; exit 1; }
set -e
rm -f "$WORK/data/keyring"
echo "== the server: new, uninitialized; the welcome makes its key and its first admin"
# With the folder it shares with Courier, as the compose files give it (S19.5.2).
docker run -d --name mk-smoke "${PF[@]}" "${LOCKED[@]}" "${SOCK[@]}" "${MOUNTS[@]}" \
  -v mkpair-smoke:/var/lib/moolakata-pairing \
  --network mk-smoke -p 127.0.0.1:37399:37373 "moolakata:$TAG" >/dev/null
wait_for uninitialized 240
echo "   uninitialized after ${i}s"
docker exec mk-smoke moolakata health >/dev/null || { echo "FAILED: not alive while uninitialized"; exit 1; }
OFFER="$(curl -s -X POST "${JSON[@]}" "$URL/ui/api/welcome/phrase")"
PHRASE="$(printf '%s' "$OFFER" | python3 -c 'import json, sys; print(" ".join(json.load(sys.stdin)["words"]))')"
BACK="$(printf '%s' "$OFFER" | python3 -c 'import json, sys
o = json.load(sys.stdin)
print(json.dumps({"token": o["token"], "words": {str(n): o["words"][n - 1] for n in o["check"]}}))')"
code="$(post /ui/api/welcome/key "$BACK")"
[[ "$code" == 200 ]] || { echo "FAILED: the key answered $code"; exit 1; }
wait_for ok 60
code="$(post /ui/api/welcome/admin '{"displayName":"Smoke Test","sex":"female","email":"smoke@example.org","password":"a long smoke passphrase"}')"
[[ "$code" == 200 ]] || { echo "FAILED: the first admin answered $code"; exit 1; }
echo "   key made, unlocked, first admin set up"
docker stop -t 10 mk-smoke >/dev/null
[[ "$(docker inspect mk-smoke --format '{{.State.ExitCode}}')" == 0 ]] || { echo "FAILED: unclean stop"; exit 1; }
echo "   stopped cleanly"
echo "== the server: restarted, locked; the phrase opens it from the host; sign-in, stop"
docker start mk-smoke >/dev/null
wait_for locked 240
echo "   locked after ${i}s"
docker exec mk-smoke moolakata health >/dev/null || { echo "FAILED: not alive while locked"; exit 1; }
echo "$PHRASE" | docker exec -i mk-smoke moolakata keys unlock >/dev/null
wait_for ok 60
echo "   unlocked and healthy"
# The session cookie is Secure: taken from the answer and sent by hand over this plain HTTP.
signin() {
  local code
  code="$(curl -s -o /dev/null -D "$WORK/signin" -w '%{http_code}' -X POST "${JSON[@]}" \
    -d '{"login":"admin","password":"a long smoke passphrase"}' "$URL/ui/api/session")"
  [[ "$code" == 200 ]] || { echo "FAILED: sign-in answered $code"; exit 1; }
  SESSION="$(grep -io 'mk_session=[^;]*' "$WORK/signin" | head -1)"
  [[ -n "$SESSION" ]] || { echo "FAILED: sign-in set no session"; exit 1; }
}
signin
get() { curl -sf -H "Cookie: $SESSION" "$URL$1"; }
echo "   signed in"
echo "== the server: a document uploaded and read, as the server reads one (S9.8.4)"
# Read by the server's own worker under this architecture's seccomp filter, Landlock, -I and no
# environment, on the read-only root: a filter that refuses what the reader needs fails the
# read, and one that refuses nothing fails the worker's self-test below.
docker exec mk-smoke python -c '
import sys
from PIL import Image, ImageDraw, ImageFont
img = Image.new("RGB", (420, 130), "white")
pen = ImageDraw.Draw(img)
for i, text in enumerate(["CORNER STORE", "OCT 9, 2026", "TOTAL 12.34"]):
    pen.text((24, 20 + i * 30), text, fill=(20, 20, 20), font=ImageFont.load_default(size=20))
img.save(sys.stdout.buffer, "PNG")' > "$WORK/document.png"
RID="$(curl -sf -H "Cookie: $SESSION" -H "Origin: $URL" \
  -F "file=@$WORK/document.png;filename=document.png" "$URL/ui/api/documents" \
  | python3 -c 'import json, sys; print(json.load(sys.stdin)["id"])')" \
  || { echo "FAILED: the upload was refused"; exit 1; }
for i in $(seq 1 300); do
  READ="$(get "/ui/api/documents/$RID" | python3 -c 'import json, sys
r = json.load(sys.stdin)
print(r["readStatus"], r["amount"], r["readMethod"], r["readError"] or "")')"
  [[ "$READ" == waiting* || "$READ" == reading* ]] || break
  sleep 1
done
[[ "$READ" == "read 12.34 ocr"* ]] || {
  echo "FAILED: the document read as: $READ"; docker logs mk-smoke 2>&1 | tail -20; exit 1; }
echo "   read by OCR in the server's worker after ${i}s, total 12.34"
SANDBOX="$(get /ui/api/settings/documents | python3 -c 'import json, sys; print(json.load(sys.stdin)["fileSandbox"])')"
echo "   Settings › Documents: the reader kept out of the data directory: $SANDBOX"
# The worker's self-test in the running container: no socket, no signal to the server, no
# environment, no core, and the data directory closed wherever Landlock holds (S9.8.4.2).
docker exec mk-smoke python -I -c '
from moolakata.documents.reading import Worker
w = Worker("/var/lib/moolakata")
try:
    out = w.call("selftest", path="/var/lib/moolakata")
    assert "error" not in out, out
    s = w.state
    assert s["seccomp"] and s["core"], ("sandbox", s)
    assert out["network"] is False and out["local"] is False and out["signal"] is False, out
    assert set(out["environment"]) <= {"OMP_NUM_THREADS", "LC_CTYPE"}, out["environment"]
    assert out["path"] is (not s["landlock"]), ("the data directory", s, out)
    print("   the worker: seccomp, no core, Landlock", "on" if s["landlock"] else "not offered")
finally:
    w.stop()' || { echo "FAILED: the worker's sandbox"; exit 1; }
[[ "$SANDBOX" != False ]] || docker exec mk-smoke python -I -c '
from moolakata.sandbox import landlock_abi; assert landlock_abi() < 1' \
  || { echo "FAILED: Landlock is offered but the server says its reader is not kept out"; exit 1; }

echo "== Courier: locked and unpaired at its start; paired by the server through their folder"
docker volume create mkcr-smoke >/dev/null
# As the compose files run it (S19.3.1, S19.3.2): its own volume, the folder it shares with the
# server read only, its socket on a tmpfs of its account, and its one address, by the name
# Settings › Courier calls it at by default.
CR=(-v mkcr-smoke:/var/lib/moolakata-courier -v mkpair-smoke:/var/lib/moolakata-pairing:ro
    --tmpfs /run/moolakata-courier:uid=10003,gid=10003,mode=0700
    --network mk-smoke --network-alias courier --ip "$COURIER_IP" -e "MOOLAKATA_COURIER_HOST=$COURIER_IP")
courier_up() {
  docker run -d --name mkcr-smoke "${PF[@]}" "${LOCKED[@]}" "${CR[@]}" "moolakata-courier:$TAG" >/dev/null
  for i in $(seq 1 60); do docker exec mkcr-smoke moolakata-courier status >/dev/null 2>&1 && return; sleep 1; done
  echo "FAILED: Courier did not answer"; docker logs mkcr-smoke; exit 1
}
courier_stop() {
  docker stop -t 10 mkcr-smoke >/dev/null
  [[ "$(docker inspect mkcr-smoke --format '{{.State.ExitCode}}')" == 0 ]] || { echo "FAILED: unclean stop"; exit 1; }
  docker rm mkcr-smoke >/dev/null
  echo "   stopped cleanly"
}
# One field of its status, as its own status command gives its fields (`--json`), never its words,
# which are its table's (S17.3.11); a field it leaves out, or null, is empty. Read whole before it
# is looked at: under pipefail a reader that stops early fails the pipe.
courier_field() {
  docker exec mkcr-smoke moolakata-courier status --json | python3 -c 'import json, sys
v = json.load(sys.stdin).get(sys.argv[1])
print("" if v is None else v)' "$1"
}
# Its state: unpaired, waiting or paired; locked or unlocked.
courier_state() {
  local state locked
  state="$(courier_field state)"; locked="$(courier_field locked)"
  echo "$state, $([[ "$locked" == True ]] && echo locked || echo unlocked)"
}
courier_fingerprint() { courier_field fingerprint; }
# Whether Courier's log holds this text.
courier_logged() { local log; log="$(docker logs mkcr-smoke 2>&1)"; [[ "$log" == *"$1"* ]]; }
# Courier's state as Settings › Courier shows it.
courier_view() {
  get /ui/api/settings/courier | python3 -c 'import json, sys
v = json.load(sys.stdin)
print(v["state"], v["via"] or "-", "locked" if v["locked"] else "unlocked", v["fingerprint"] or "-",
      v["courierVersion"] or "-")'
}
# Until Settings › Courier shows Courier paired beside the server, unlocked, with the fingerprint
# Courier itself names, at most this many seconds.
paired_beside() {
  for i in $(seq 1 "$1"); do
    SHOWN="$(courier_fingerprint)"
    VIEW="$(courier_view)"
    [[ -n "$SHOWN" && "$VIEW" == "paired folder unlocked $SHOWN "* ]] && return 0
    sleep 1
  done
  echo "FAILED: Settings › Courier shows $VIEW, Courier ${SHOWN:-no fingerprint}"
  docker logs mk-smoke 2>&1 | tail -20; docker logs mkcr-smoke 2>&1 | tail -20; exit 1
}
apost() { curl -s -o "$WORK/answer" -w '%{http_code}' -X POST -H "Cookie: $SESSION" "${JSON[@]}" "$URL$1"; }
courier_up
[[ "$(courier_state)" == "unpaired, locked" ]] || [[ "$(courier_state)" == "waiting, locked" ]] \
  || { echo "FAILED: Courier started $(courier_state)"; exit 1; }
echo "   started unpaired and locked"
courier_logged "listening on $COURIER_IP:37376" \
  || { echo "FAILED: Courier does not listen on its one address"; docker logs mkcr-smoke; exit 1; }
# The server, unlocked with no Courier ever paired, leaves a code in their folder at its minute's
# check; Courier takes it, and the next check pairs them and confirms it (S19.5.2).
paired_beside 200
[[ "$(courier_state)" == "paired, unlocked" ]] || { echo "FAILED: Courier is $(courier_state)"; exit 1; }
docker exec mk-smoke test ! -e /var/lib/moolakata-pairing/code \
  || { echo "FAILED: the code is still in the folder once used"; exit 1; }
echo "   paired beside the server after ${i}s and confirmed by it, fingerprint $SHOWN on both sides"
# Its page, on the same address as the server's calls, for a Courier installed on its own.
docker exec mkcr-smoke python -c '
import ssl, sys, urllib.request
ctx = ssl._create_unverified_context()
with urllib.request.urlopen(f"https://{sys.argv[1]}:37376/", context=ctx, timeout=10) as r:
    text = r.read().decode()
    assert r.status == 200 and "<h2>Courier</h2>" in text and "MoolaKata" not in text, text[:300]' \
  "$COURIER_IP" || { echo "FAILED: its page"; exit 1; }
echo "   its page answers on its address"
courier_stop
echo "== Courier: locked after a restart, unlocked by the server's next status call"
courier_up
# Its own word at its start, since the server may unlock it at any moment from then on.
courier_logged ": paired, locked until the server unlocks it" \
  || { echo "FAILED: restarted, Courier did not start locked"; docker logs mkcr-smoke; exit 1; }
# The server asks for its status every minute and unlocks a locked Courier at once (S19.4.2).
for i in $(seq 1 150); do
  [[ "$(courier_state)" == "paired, unlocked" ]] && break
  sleep 1
done
[[ "$(courier_state)" == "paired, unlocked" ]] || {
  echo "FAILED: the server did not unlock Courier"; docker logs mkcr-smoke 2>&1 | tail -20; exit 1; }
echo "   unlocked by the server after ${i}s"
[[ -n "$(courier_field server)" ]] \
  || { echo "FAILED: its status names no server"; exit 1; }
# It runs the server's own release, the one it speaks to alone (S19.5.4).
[[ "$(courier_field version)" == "$VERSION" ]] \
  || { echo "FAILED: its status names version $(courier_field version), not $VERSION"; exit 1; }
# Its status as the server read it, the version among it (S19.8), once the server has written
# down the unlock it made.
for i in $(seq 1 20); do
  VIEW="$(courier_view)"
  [[ "$VIEW" == "paired folder unlocked $SHOWN $VERSION" ]] && break
  sleep 1
done
[[ "$VIEW" == "paired folder unlocked $SHOWN $VERSION" ]] || { echo "FAILED: Settings › Courier shows $VIEW"; exit 1; }
echo "   its status read by the server: version $VERSION"
echo "== Courier: unpaired from Settings › Courier, then paired again by Pair, through the folder"
# Unpair and Pair ask for the password given within ten minutes (S13.7.2): signed in again.
signin
code="$(apost /ui/api/settings/courier/unpair)"
[[ "$code" == 200 ]] || { echo "FAILED: Unpair answered $code: $(cat "$WORK/answer")"; exit 1; }
[[ "$(courier_state)" == "unpaired, locked" ]] || { echo "FAILED: unpaired, Courier is $(courier_state)"; exit 1; }
code="$(apost /ui/api/settings/courier/pairings)"
[[ "$code" == 201 ]] || { echo "FAILED: Pair answered $code: $(cat "$WORK/answer")"; exit 1; }
python3 -c 'import json, sys; a = json.load(open(sys.argv[1])); assert a["code"] is None and a["via"] == "folder", a' \
  "$WORK/answer" || { echo "FAILED: Pair showed a code: $(cat "$WORK/answer")"; exit 1; }
# The server calls Courier's address every 15 seconds while an admin's code waits (S19.5.2).
paired_beside 90
echo "   paired again after ${i}s, the code never shown"
courier_stop
docker stop -t 10 mk-smoke >/dev/null
[[ "$(docker inspect mk-smoke --format '{{.State.ExitCode}}')" == 0 ]] || { echo "FAILED: unclean stop"; exit 1; }
echo "   stopped cleanly"

echo "== the connector: no vault, and its page's welcome makes one"
docker volume create mkc-smoke >/dev/null
CM=(-v mkc-smoke:/var/lib/moolakata-connector --tmpfs /run/moolakata-connector:uid=10002,gid=10002,mode=0700
    -e MOOLAKATA_CONNECTOR_NAMES=127.0.0.1)
connector_up() {
  docker run -d --name mkc-smoke "${PF[@]}" "${LOCKED[@]}" "${CM[@]}" "moolakata-connector:$TAG" >/dev/null
  for i in $(seq 1 60); do docker exec mkc-smoke moolakata-connector status >/dev/null 2>&1 && return; sleep 1; done
  echo "FAILED: the connector did not answer"; docker logs mkc-smoke; exit 1
}
connector_stop() {
  docker stop -t 10 mkc-smoke >/dev/null
  [[ "$(docker inspect mkc-smoke --format '{{.State.ExitCode}}')" == 0 ]] || { echo "FAILED: unclean stop"; exit 1; }
  docker rm mkc-smoke >/dev/null
  echo "   stopped cleanly"
}
# One field of its status, as its own status command gives its fields (`--json`), never its words,
# which are its table's (S17.3.11); a field it leaves out, or null, is empty. Read whole before it
# is looked at: under pipefail a reader that stops early fails the pipe.
connector_field() {
  docker exec mkc-smoke moolakata-connector status --json | python3 -c 'import json, sys
v = json.load(sys.stdin).get(sys.argv[1])
print("" if v is None else v)' "$1"
}
connector_up
[[ -z "$(connector_field vault)" ]] || { echo "FAILED: a vault before the welcome"; exit 1; }
# The welcome as a browser goes through it, over HTTPS against the page's own certificate.
WORDS="$(docker exec mkc-smoke python -c '
import re, ssl, urllib.error, urllib.parse, urllib.request
base = "https://127.0.0.1:37374"
ctx = ssl.create_default_context(cafile="/var/lib/moolakata-connector/tls/cert.pem")
class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None
opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), Stay)
def post(path, form):
    data = urllib.parse.urlencode(form).encode()
    req = urllib.request.Request(base + path, data=data, headers={"Origin": base})
    try:
        with opener.open(req) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()
status, text = post("/welcome", {})
token = re.search(r"name=\"token\" value=\"([^\"]+)\"", text).group(1)
words = re.findall(r"<b>([a-z]+)</b>", text.split("class=\"words\"")[1].split("</div></div>")[0])
status, text = post("/welcome/check", {"token": token, "kept": "yes"})
picks = [int(n) for n in re.findall(r"name=\"word(\d+)\"", text)]
status, text = post("/welcome/vault", {"token": token, **{f"word{n}": words[n - 1] for n in picks}})
assert status == 303 and len(words) == 12 and len(picks) == 3, (status, text[:300])
print(" ".join(words))')"
[[ "$(connector_field locked)" == False ]] || { echo "FAILED: the welcome left it locked"; exit 1; }
# It runs the server's own release, the one it speaks to alone (S18.4.3).
[[ "$(connector_field version)" == "$VERSION" ]] \
  || { echo "FAILED: its status names version $(connector_field version), not $VERSION"; exit 1; }
echo "   its page made the vault, unlocked"
connector_stop
echo "== the connector: locked after a restart, unlocked with its words"
connector_up
[[ "$(connector_field locked)" == True ]] || { echo "FAILED: not locked"; exit 1; }
echo "$WORDS" | docker exec -i mkc-smoke moolakata-connector unlock >/dev/null 2>&1
[[ "$(connector_field locked)" == False ]] || { echo "FAILED: not unlocked"; exit 1; }
echo "   unlocked"
connector_stop
names=("${BUILDS[@]%% *}")
echo "smoke passed for ${PLATFORM:-this host}: ${names[*]/%/:$TAG}"
