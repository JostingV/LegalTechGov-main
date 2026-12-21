package ec.legaltechgov;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.*;
import io.grpc.*;
import org.hyperledger.fabric.client.*;
import org.hyperledger.fabric.client.identity.*;
import org.hyperledger.fabric.protos.common.Block;
import javax.net.ssl.*;
import java.nio.file.*;
import java.net.InetSocketAddress;
import java.security.*;
import java.util.*;
import java.util.concurrent.*;

/**
 * Puente HTTPS interno sobre el cliente oficial Fabric Gateway para Java (S7).
 * Tres operaciones: estado de la red, registrar una raíz Merkle y consultarla.
 * Solo la aplicación, con su token, puede llamarlo; las lecturas no escriben en el ledger.
 */
public final class AnchorGateway {
    static final ObjectMapper JSON = new ObjectMapper();
    static final String CHANNEL = "legaltech";
    static Network network;
    static String token;
    static void failure(HttpExchange exchange, Exception error) throws Exception {
        if (error instanceof GatewayException gatewayError) {
            for (var detail : gatewayError.getDetails()) {
                String message = detail.getMessage();
                for (String code : List.of("BATCH_ALREADY_EXISTS", "FORBIDDEN_WRITER", "FORBIDDEN_MSP", "INVALID_ARGUMENTS", "INVALID_SCHEMA")) {
                    if (message.contains(code)) {
                        reply(exchange, code.equals("BATCH_ALREADY_EXISTS") ? 409 : code.startsWith("FORBIDDEN") ? 403 : 422,
                              Map.of("error", code.toLowerCase(Locale.ROOT)));
                        return;
                    }
                }
            }
        }
        reply(exchange,503,Map.of("error","fabric_unavailable"));
    }
    static void reply(HttpExchange exchange, int status, Object value) throws Exception {
        byte[] bytes = JSON.writeValueAsBytes(value);
        exchange.getResponseHeaders().set("Content-Type", "application/json");
        exchange.getResponseHeaders().set("Cache-Control", "no-store");
        exchange.sendResponseHeaders(status, bytes.length);
        try (var out = exchange.getResponseBody()) { out.write(bytes); }
    }
    static Map<String,Object> enrich(byte[] bytes) throws Exception {
        Map<String,Object> result = JSON.readValue(bytes, Map.class);
        byte[] blockBytes = network.getContract("qscc").evaluateTransaction("GetBlockByTxID", CHANNEL, result.get("tx_id").toString());
        result.put("block_number", Block.parseFrom(blockBytes).getHeader().getNumber());
        result.put("channel", CHANNEL); result.put("contract", "auditanchor");
        return result;
    }
    static void handle(HttpExchange exchange) throws Exception {
        if (!MessageDigest.isEqual(("Bearer "+token).getBytes(java.nio.charset.StandardCharsets.UTF_8),
                Objects.toString(exchange.getRequestHeaders().getFirst("Authorization"),"").getBytes(java.nio.charset.StandardCharsets.UTF_8))) {
            reply(exchange,403,Map.of("error","forbidden")); return;
        }
        String path=exchange.getRequestURI().getPath();
        Contract contract=network.getContract("auditanchor");
        if (exchange.getRequestMethod().equals("GET") && path.equals("/status")) {
            contract.evaluateTransaction("consultarRaiz", "0".repeat(64));
            reply(exchange,200,Map.of("available",true,"channel",CHANNEL,"contract","auditanchor","consensus","Raft","peers_configured",2)); return;
        }
        if (exchange.getRequestMethod().equals("GET") && path.matches("/roots/[0-9a-f]{64}")) {
            byte[] value=contract.evaluateTransaction("consultarRaiz",path.substring(7));
            reply(exchange,value.length==0?404:200,value.length==0?Map.of("error","not_found"):enrich(value)); return;
        }
        if (exchange.getRequestMethod().equals("POST") && path.equals("/roots")) {
            byte[] body=exchange.getRequestBody().readNBytes(2049);
            if(body.length>2048) { reply(exchange,413,Map.of("error","body_too_large")); return; }
            Map<String,Object> data=JSON.readValue(body,Map.class);
            if (!data.keySet().equals(Set.of("batch_id","root","record_count","closed_at","schema_version"))) {
                reply(exchange,400,Map.of("error","invalid_schema")); return;
            }
            var committed=contract.newProposal("registrarRaiz").addArguments(data.get("batch_id").toString(),data.get("root").toString(),data.get("record_count").toString(),data.get("closed_at").toString(),data.get("schema_version").toString()).build().endorse().submitAsync();
            var status=committed.getStatus();
            if(!status.isSuccessful()) { reply(exchange,409,Map.of("error","commit_rejected")); return; }
            Map<String,Object> result=JSON.readValue(committed.getResult(),Map.class);
            result.put("block_number",status.getBlockNumber()); result.put("channel",CHANNEL); result.put("contract","auditanchor");
            reply(exchange,201,result); return;
        }
        reply(exchange,404,Map.of("error","not_found"));
    }
    public static void main(String[] args) throws Exception {
        token=Files.readString(Path.of("/certs/fabric.token")).trim();
        var credentials=TlsChannelCredentials.newBuilder().trustManager(Path.of("/identity/peer-ca.crt").toFile())
            .keyManager(Path.of("/identity/tls/client.crt").toFile(),Path.of("/identity/tls/client.key").toFile()).build();
        var grpc=Grpc.newChannelBuilder("peer0.cj.legaltech.local:7051",credentials).build();
        Path certPath; Path keyPath;
        try(var files=Files.list(Path.of("/identity/msp/signcerts"))) { certPath=files.findFirst().orElseThrow(); }
        try(var files=Files.list(Path.of("/identity/msp/keystore"))) { keyPath=files.findFirst().orElseThrow(); }
        var cert=Identities.readX509Certificate(Files.newBufferedReader(certPath));
        var key=Identities.readPrivateKey(Files.newBufferedReader(keyPath));
        var tlsCert=Identities.readX509Certificate(Files.newBufferedReader(Path.of("/identity/tls/client.crt")));
        var gateway=Gateway.newInstance().identity(new X509Identity("CJMSP",cert)).signer(Signers.newPrivateKeySigner(key)).connection(grpc)
            .tlsClientCertificateHash(MessageDigest.getInstance("SHA-256").digest(tlsCert.getEncoded()))
            .evaluateOptions(o->o.withDeadlineAfter(10,TimeUnit.SECONDS)).endorseOptions(o->o.withDeadlineAfter(15,TimeUnit.SECONDS))
            .submitOptions(o->o.withDeadlineAfter(10,TimeUnit.SECONDS)).commitStatusOptions(o->o.withDeadlineAfter(30,TimeUnit.SECONDS)).connect();
        network=gateway.getNetwork(CHANNEL);
        // Certificado HTTPS emitido por la CA del piloto (servicio init).
        char[] password=Files.readString(Path.of("/certs/gateway/password")).trim().toCharArray();
        var ks=KeyStore.getInstance("PKCS12");
        try(var in=Files.newInputStream(Path.of("/certs/gateway/server.p12"))) { ks.load(in,password); }
        var kmf=KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm()); kmf.init(ks,password);
        var ssl=SSLContext.getInstance("TLSv1.3"); ssl.init(kmf.getKeyManagers(),null,null);
        var server=HttpsServer.create(new InetSocketAddress(8443),32);
        server.setHttpsConfigurator(new HttpsConfigurator(ssl){public void configure(HttpsParameters p){
            var options=ssl.getDefaultSSLParameters();options.setProtocols(new String[]{"TLSv1.3"});p.setSSLParameters(options);
        }});
        server.createContext("/",exchange->{try {handle(exchange);} catch(Exception error) {
            try {failure(exchange,error);} catch(Exception ignored) {exchange.close();}
            System.err.println(error.getClass().getSimpleName()+": "+error.getMessage());
        }});
        server.setExecutor(Executors.newFixedThreadPool(8)); server.start();
        Runtime.getRuntime().addShutdownHook(new Thread(()->{server.stop(1);gateway.close();grpc.shutdown();}));
    }
}
