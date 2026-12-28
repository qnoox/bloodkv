import com.sun.net.httpserver.HttpServer;
import java.net.*;
import java.net.http.*;
import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import java.util.regex.*;
import java.util.stream.*;

/**
 * Counts the visitors of a website: today, this week, and who is there right now. A day takes 12 KB at most, whether a
 * thousand people came or a billion. No packages, and nothing to compile:
 *
 *   build/bloodkv &
 *   java examples/Visitors.java                 then open http://localhost:8080, and http://localhost:8080/numbers
 */
class Visitors {
    static final String AT = System.getenv().getOrDefault("BLOODKV", "http://localhost:6379");
    static final HttpClient WEB = HttpClient.newHttpClient();

    /** A command as an address: /pfadd/visitors:2026-12-28/ann. The answer is {"result": ...}. */
    static String kv(Object... command) throws Exception {
        var path = Stream.of(command).map(x -> URLEncoder.encode(x.toString(), StandardCharsets.UTF_8).replace("+", "%20")).collect(Collectors.joining("/", "/", ""));
        var answer = WEB.send(HttpRequest.newBuilder(URI.create(AT + path)).build(), HttpResponse.BodyHandlers.ofString()).body();
        Matcher m = Pattern.compile("\\{\"result\":(.*)}").matcher(answer.strip());
        if (!m.matches()) throw new IllegalStateException(answer);
        return m.group(1);
    }

    static String day(int ago) { return "visitors:" + LocalDate.now().minusDays(ago); }

    static void came(String who) throws Exception {
        kv("PFADD", day(0), who);
        kv("EXPIRE", day(0), 8 * 24 * 3600);
        kv("ZADD", "online", System.currentTimeMillis(), who);
    }

    static String numbers() throws Exception {
        kv("ZREMRANGEBYSCORE", "online", "-inf", System.currentTimeMillis() - 5 * 60_000);
        var week = IntStream.range(0, 7).mapToObj(Visitors::day);
        return "now %s, today %s, this week %s%n".formatted(kv("ZCARD", "online"), kv("PFCOUNT", day(0)), kv(Stream.concat(Stream.of("PFCOUNT"), week).toArray()));
    }

    public static void main(String[] args) throws Exception {
        int port = Integer.parseInt(System.getenv().getOrDefault("PORT", "8080"));
        var server = HttpServer.create(new InetSocketAddress(port), 0);
        server.createContext("/", exchange -> {
            String text;
            try {
                var name = exchange.getRequestURI().getQuery();  // ?ann, to try it alone
                if (exchange.getRequestURI().getPath().equals("/numbers")) text = numbers();
                else { came(name != null ? name : exchange.getRemoteAddress().getAddress().getHostAddress()); text = "Hello!\n"; }
            } catch (Exception e) { text = "BloodKV does not answer: " + e + "\n"; }
            byte[] out = text.getBytes(StandardCharsets.UTF_8);
            exchange.sendResponseHeaders(200, out.length);
            try (var body = exchange.getResponseBody()) { body.write(out); }
        });
        server.start();
        System.out.println("http://localhost:" + port);
    }
}
