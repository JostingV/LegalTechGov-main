FROM nginx:1.28-alpine
RUN addgroup -g 10001 app && adduser -D -u 10001 -G app app
COPY run.sh /run-proxy.sh
ENTRYPOINT ["sh", "/run-proxy.sh"]
