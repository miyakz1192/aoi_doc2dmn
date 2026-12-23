import com.google.gson.*;
import java.io.File;
import java.nio.file.*;
import java.util.*;
import org.kie.api.io.Resource;
import org.kie.dmn.api.core.*;
import org.kie.dmn.core.internal.utils.DMNRuntimeBuilder;
import org.kie.internal.io.ResourceFactory;

public class Crosscheck {
    static Map<String, DMNRuntime> runtimes = new HashMap<>();
    static Map<String, DMNModel> models = new HashMap<>();

    static DMNModel modelOf(String path) {
        if (!models.containsKey(path)) {
            Resource res = ResourceFactory.newFileResource(new File(path));
            DMNRuntime runtime = DMNRuntimeBuilder.fromDefaults()
                .buildConfiguration()
                .fromResources(List.of(res))
                .getOrElseThrow(RuntimeException::new);
            runtimes.put(path, runtime);
            models.put(path, runtime.getModels().get(0));
        }
        return models.get(path);
    }

    public static void main(String[] args) throws Exception {
        JsonArray cases = JsonParser.parseString(Files.readString(Path.of(args[0]))).getAsJsonArray();
        JsonArray out = new JsonArray();
        for (JsonElement el : cases) {
            JsonObject c = el.getAsJsonObject();
            JsonObject result = new JsonObject();
            try {
                String path = c.get("dmn").getAsString();
                DMNModel model = modelOf(path);
                DMNRuntime runtime = runtimes.get(path);
                DMNContext ctx = runtime.newContext();
                for (Map.Entry<String, JsonElement> e : c.getAsJsonObject("facts").entrySet()) {
                    ctx.set(e.getKey(), e.getValue().getAsString());
                }
                DMNResult res = runtime.evaluateByName(model, ctx, c.get("decision").getAsString());
                Object value = res.getContext().get(c.get("decision").getAsString());
                if (value instanceof Map<?, ?> map) {
                    for (Map.Entry<?, ?> e : map.entrySet()) {
                        result.addProperty(String.valueOf(e.getKey()),
                            e.getValue() == null ? null : String.valueOf(e.getValue()));
                    }
                } else if (value != null) {
                    result.addProperty("value", String.valueOf(value));
                }
                StringBuilder messages = new StringBuilder();
                for (DMNMessage m : res.getMessages()) {
                    messages.append(m.getLevel()).append(": ").append(m.getText()).append(" | ");
                }
                if (messages.length() > 0) result.addProperty("messages", messages.toString());
            } catch (Exception exc) {
                result.addProperty("error", exc.getClass().getSimpleName() + ": " + exc.getMessage());
            }
            JsonObject row = new JsonObject();
            row.add("case", c);
            row.add("result", result);
            out.add(row);
        }
        Files.writeString(Path.of(args[1]), new GsonBuilder().setPrettyPrinting()
            .disableHtmlEscaping().create().toJson(out));
        System.out.println("cases: " + cases.size());
    }
}
