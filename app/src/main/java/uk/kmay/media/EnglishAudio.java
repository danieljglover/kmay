package uk.kmay.media;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import org.json.JSONArray;
import org.json.JSONObject;

/** Speech verification is mandatory for films and episodes resolved through the media proxy. */
final class EnglishAudio {
    private EnglishAudio() {}

    static final String NONE = "No playable source with verified English dialogue";
    static final String SEARCH = "Finding the best source with English dialogue";

    static void requireProxy(JSONObject status) throws IOException {
        JSONObject features = status.optJSONObject("features");
        if (status.optInt("api_version") != 1 || features == null || features.optInt("english_audio") < 1)
            throw new IOException("Update the media proxy to check for English dialogue.");
        if (!status.optBoolean("speech_ready"))
            throw new IOException("The proxy's English dialogue detector is unavailable. Check the server setup.");
    }

    static boolean verified(JSONObject stream) {
        return "en".equals(stream.optString("audio_language"))
                && "speech".equals(stream.optString("audio_verification"))
                && !stream.optBoolean("_web") && !stream.optBoolean("live");
    }

    static List<JSONObject> streams(JSONArray offers) {
        List<JSONObject> checked = new ArrayList<>();
        for (JSONObject offer : Net.objects(offers)) if (verified(offer)) checked.add(offer);
        return checked;
    }

    /** The server isolates and samples one track. A missing tag is safe only for that single track. */
    static boolean track(String language, int tracks) {
        return tracks == 1 && (language == null || language.isEmpty() || "und".equalsIgnoreCase(language)
                || language.matches("(?i)(en|eng)([-_][a-z0-9]{2,8})*|english"));
    }
}
