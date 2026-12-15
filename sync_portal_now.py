"""Executa sincronização imediata do Portal Qualidade Plasmoto (WebApp/Sheets) para o Agente."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.agent_service import SGQAgentService


def main() -> None:
    svc = SGQAgentService(auto_sync_portal=False)
    res = svc.sync_portal_cloud(force=True)
    print("SYNC_RESULT:", res)
    snap = svc.portal_cloud.snapshot
    machines = snap.get("machines") or {}
    print(f"MAQUINAS_LIDAS: {len(machines)}")
    for k in sorted(machines.keys(), key=lambda x: int(x)):
        m = machines[k]
        if m.get("op") or m.get("peca") or m.get("prod") or m.get("refugo") or m.get("molde"):
            print(
                f"  M{int(k):02d} | OP={m.get('op')} | Molde={m.get('molde')} | "
                f"Peca={m.get('peca')} ({m.get('descricao')}) | "
                f"Prod={m.get('prod')}/{m.get('meta')} | Refugo={m.get('refugo')} | "
                f"Status={m.get('status')} ({m.get('workflowStage')}) | Op={m.get('lastOperator')}"
            )
    print(f"RNCS: {len(snap.get('rncs') or [])} | LAUDOS: {len(snap.get('laudos') or [])} | EVENTOS: {len(snap.get('recent_events') or [])}")


if __name__ == "__main__":
    main()
