# Calibre-Web Automated

Ebook library server with OPDS for KOReader on the Kindle.

- UI: https://calibre.<tailnet> (Tailscale ingress)
- KOReader OPDS catalog: `https://calibre.<tailnet>/opds`
- Ingest: `books/ingest` on the shared media PVC (Shelfmark downloads land here)
- Library: `books/library` on the shared media PVC
- First run: log in with the default admin account and change the password.
