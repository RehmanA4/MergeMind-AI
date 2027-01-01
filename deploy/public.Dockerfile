FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
WORKDIR /site
COPY index.html style.css demo.js mergemind.svg inter-latin.woff2 evidence.json* healthz _headers *.txt /site/
USER 65532:65532
EXPOSE 8080
ENTRYPOINT ["python", "-B", "-m", "http.server", "8080", "--bind", "0.0.0.0"]
