# Shelfmark

Book search/request front end. Downloads land in `books/ingest` on the
shared media PVC, where Calibre-Web Automated imports them automatically.

- UI: https://shelfmark.<tailnet> (Tailscale ingress)
- Configure sources and the existing in-cluster Prowlarr / SABnzbd
  (`prowlarr.media-server.svc.cluster.local:9696`,
  `sabnzbd.media-server.svc.cluster.local:8080`) in Settings on first run.
