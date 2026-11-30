FROM node:22-alpine
WORKDIR /chaincode
COPY package*.json ./
RUN npm install --omit=dev --ignore-scripts && npm cache clean --force
COPY anchor.js ./
USER node
CMD ["node", "anchor.js"]
