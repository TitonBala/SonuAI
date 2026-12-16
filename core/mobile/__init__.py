"""Public API for SonuAI's versioned cross-platform mobile bridge."""
from core.version import __version__

from core.mobile.mobile_bridge import SonuMobileBridge, detect_lan_ipv4, get_mobile_bridge
from core.mobile.qr_generator import encode_qr_matrix, render_qr_png_bytes
from core.mobile.rendezvous import (
    compute_request_hmac,
    decrypt_endpoint_payload,
    derive_rendezvous_topic,
    encrypt_endpoint_payload,
    fetch_dead_drop,
    publish_dead_drop,
)
from core.mobile.cloud_tunnel import HybridEdgeManager, detect_all_lan_ipv4s, probe_stun_public_endpoint

__all__ = [
    "__version__",
    "SonuMobileBridge",
    "HybridEdgeManager",
    "get_mobile_bridge",
    "detect_lan_ipv4",
    "detect_all_lan_ipv4s",
    "probe_stun_public_endpoint",
    "encode_qr_matrix",
    "render_qr_png_bytes",
    "derive_rendezvous_topic",
    "encrypt_endpoint_payload",
    "decrypt_endpoint_payload",
    "publish_dead_drop",
    "fetch_dead_drop",
    "compute_request_hmac",
]
