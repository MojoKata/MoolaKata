"""Dev mode's bitcoin chain (requirements S17.7, S19.10.2): canned transactions, the same for an
address every time, so a wallet has a history without reaching any explorer. About one address
in six received coins, and about one in four of those spent half of them later, its change
back to it. Dated from the moment the server reads at, its clock, so a server on a fixed clock
(the generated mockup's) is answered the same every time; a block about every ten minutes."""

import datetime as dt
import hashlib

TIP = 919_402  # the chain's height at the moment read
OTHER = "bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4"  # someone else's
FEE = 1_420


class Stub:
    def __init__(self, src) -> None:
        self.at = src.at

    def test(self) -> dict:
        return {"height": TIP, "server": None, "certificate": None}

    def read(self, wanted: list[str]) -> dict:
        noon = self.at.replace(hour=12, minute=0, second=0, microsecond=0)

        def block(when: dt.datetime) -> tuple[int, int]:
            depth = int((self.at - when).total_seconds()) // 600 + 1
            return TIP - depth + 1, int(when.timestamp())

        by_address: dict[str, list[str]] = {}
        txs: dict[str, dict] = {}
        for a in wanted:
            h = hashlib.sha256(a.encode()).digest()
            by_address[a] = []
            if h[0] >= 42:
                continue
            sats = (h[1] * 256 + h[2]) * 700 + 1_000_000
            got = noon - dt.timedelta(days=60 + h[3] * 5)
            height, when = block(got)
            txid = hashlib.sha256(b"in" + h).hexdigest()
            txs[txid] = {
                "height": height,
                "time": when,
                "inputs": [{"address": None, "sats": None}],
                "outputs": [{"address": a, "sats": sats}],
                "fee": None,
            }
            by_address[a].append(txid)
            if h[4] < 64:
                spent = noon - dt.timedelta(days=5 + h[5] % 50)
                height, when = block(spent)
                txid = hashlib.sha256(b"out" + h).hexdigest()
                txs[txid] = {
                    "height": height,
                    "time": when,
                    "inputs": [{"address": a, "sats": sats}],
                    "outputs": [
                        {"address": OTHER, "sats": sats // 2},
                        {"address": a, "sats": sats - sats // 2 - FEE},
                    ],
                    "fee": FEE,
                }
                by_address[a].append(txid)
        return {"height": TIP, "addresses": by_address, "transactions": txs}
