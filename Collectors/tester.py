#!/usr/bin/env python3

import signal
import time

from SNMPNetThread import SNMPNetThread


def main() -> None:
    poller = SNMPNetThread(
        host="192.168.0.2",
        port=161,
        community="frkbmb",
        if_index=1026,
        interval=1,
        swap_rx_tx=True,
        dl_max_mbps=500.0,
        ul_max_mbps=50.0,
    )
    poller.start()

    try:
        while True:
            latest = poller.get_latest()
            v1 = latest["v1"]
            print(f"{v1['label']}: {v1['value']:5.1f}/{v1['max_value']}")
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nStopping SNMPNetThread...")
        poller.stop()
        poller.join(timeout=5.0)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    main()