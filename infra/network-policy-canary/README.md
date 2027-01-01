# Network policy canary

This temporary canary tests ingress enforcement in its own namespace. The
allowed probe should receive `network-policy-canary`; the denied probe should
time out. Run these only after an authorized GitOps rollout:

```sh
kubectl --context tailscale-operator.ratfish-company.ts.net -n network-policy-canary exec deploy/probe-allowed -- wget -T 5 -qO- http://server:8080/
kubectl --context tailscale-operator.ratfish-company.ts.net -n network-policy-canary exec deploy/probe-denied -- wget -T 5 -qO- http://server:8080/
```

Confirm the allowed probe succeeds before interpreting a denied probe failure;
DNS, service, or pod failures can also cause a failure. BusyBox `nc` supports
`-z -w 5` for a TCP-only test but does not perform an HTTP request.

The companion Flux selector patch deliberately stops the generated Flux
policies selecting existing Flux pods unless those pods have the canary label.
This changes their network isolation and must be assessed before rollout.
Remove the temporary patch and canary through Git when testing is complete.
