import asyncio
import threading
import time
from pysnmp.hlapi.v3arch.asyncio import (
    CommunityData,
    ContextData,
    ObjectIdentity,
    ObjectType,
    SnmpEngine,
    UdpTransportTarget,
    get_cmd,
)

OID_IF_HC_IN_OCTETS = "1.3.6.1.2.1.31.1.1.1.6"    # .6.<if_index>
OID_IF_HC_OUT_OCTETS = "1.3.6.1.2.1.31.1.1.1.10"  # .10.<if_index>


class SNMPNetThread(threading.Thread):
    def __init__(
        self,
        host: str = "192.168.0.2",
        port: int = 161,
        community: str = "frkbmb",
        if_index: int = 1026,
        interval: float = 2.0,
        swap_rx_tx: bool = True,
        dl_max_mbps: float = 500.0,
        ul_max_mbps: float = 50.0,
    ):
        super().__init__(daemon=True)
        self.host = host
        self.port = port
        self.community = community
        self.if_index = if_index
        self.interval = interval
        self.swap_rx_tx = swap_rx_tx
        self.dl_max_mbps = dl_max_mbps
        self.ul_max_mbps = ul_max_mbps

        self._lock = threading.Lock()
        self._stop_event = threading.Event()

        self.traffic = {
            "speed": {"rx": 0, "tx": 0},
            "total": {"recv": 0, "sent": 0},
            "average": {"rx": 0, "tx": 0},
        }
        self.average_speed = {
            "speed": {"rx": 0, "tx": 0},
            "total": {"recv": 0, "sent": 0},
            "average": {"rx": 0, "tx": 0},
        }

    def stop(self) -> None:
        self._stop_event.set()

    async def _poll_octets(
        self,
        engine: SnmpEngine,
        auth: CommunityData,
        target: UdpTransportTarget,
    ) -> tuple[int, int] | None:
        err_ind, err_stat, err_idx, var_binds = await get_cmd(
            engine,
            auth,
            target,
            ContextData(),
            ObjectType(ObjectIdentity(f"{OID_IF_HC_IN_OCTETS}.{self.if_index}")),
            ObjectType(ObjectIdentity(f"{OID_IF_HC_OUT_OCTETS}.{self.if_index}")),
        )
        if err_ind or err_stat:
            print(f"SNMP poll error: err_ind={err_ind}, err_stat={err_stat}, err_idx={err_idx}")
            return None

        return int(var_binds[0][1]), int(var_binds[1][1])

    async def _sleep_interruptible(self, seconds: float) -> None:
        deadline = time.monotonic() + seconds
        while not self._stop_event.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            await asyncio.sleep(min(0.25, remaining))

    async def _run_async(self) -> None:
        engine = SnmpEngine()
        auth = CommunityData(self.community, mpModel=1)
        target = await UdpTransportTarget.create((self.host, self.port), timeout=1.5, retries=1)

        prev = await self._poll_octets(engine, auth, target)
        if prev is None:
            print("SNMP: initial ER605 poll failed")
            return
        prev_time = time.monotonic()

        while not self._stop_event.is_set():
            await self._sleep_interruptible(self.interval)
            if self._stop_event.is_set():
                break

            curr = await self._poll_octets(engine, auth, target)
            curr_time = time.monotonic()
            if curr is None:
                continue

            dt = max(curr_time - prev_time, 1e-6)
            d_in = curr[0] - prev[0]
            d_out = curr[1] - prev[1]

            if d_in < 0:
                d_in += 1 << 64
            if d_out < 0:
                d_out += 1 << 64

            in_bps = d_in / dt
            out_bps = d_out / dt

            if self.swap_rx_tx:
                dl_mbps = (out_bps * 8) / 1_000_000
                ul_mbps = (in_bps * 8) / 1_000_000
            else:
                dl_mbps = (in_bps * 8) / 1_000_000
                ul_mbps = (out_bps * 8) / 1_000_000

            rx_gauge = min(100.0, (dl_mbps / self.dl_max_mbps) * 100.0) if self.dl_max_mbps > 0 else 0.0
            tx_gauge = min(100.0, (ul_mbps / self.ul_max_mbps) * 100.0) if self.ul_max_mbps > 0 else 0.0

            with self._lock:
                self.traffic["total"] = {"recv": curr[0], "sent": curr[1]}
                self.traffic["speed"] = {"rx": in_bps, "tx": out_bps}
                self.average_speed["total"] = {"recv": curr[0], "sent": curr[1]}
                self.average_speed["speed"] = {"rx": round(rx_gauge, 1), "tx": round(tx_gauge, 1)}

            prev, prev_time = curr, curr_time

    def run(self) -> None:
        print(f"Started SNMPNetThread (ER605 SNMP -> {self.host}:{self.port}, if={self.if_index})")
        asyncio.run(self._run_async())

    def get_latest(self) -> dict:
        with self._lock:
            rx_val = self.average_speed["speed"]["rx"]
        return {
            "v1": {
                "label": "RX",
                "value": rx_val,
                "max_value": 100,
            }
        }