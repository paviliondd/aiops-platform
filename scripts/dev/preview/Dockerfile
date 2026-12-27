FROM node:22-alpine
RUN apk add --no-cache chromium font-noto ttf-dejavu
WORKDIR /s
RUN npm init -y >/dev/null && npm i puppeteer-core@24 >/dev/null
