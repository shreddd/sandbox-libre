# Next Steps

This scaffold intentionally stops short of a full control-plane implementation.

To make it production-capable, add:

1. Real Docker API calls in `broker/providers/docker_provider.py` to create and delete containers per session.
2. Real Kubernetes API calls in `broker/providers/kubernetes_provider.py` to create:
   - one Pod
   - one Service
   - optional NetworkPolicy
3. A TTL reaper that deletes expired sessions.
4. Authentication between LibreChat and the broker.
5. Request limits, CPU and memory quotas, and persistent audit logs.
