package uk.kmay.media;

import java.io.IOException;
import java.util.Arrays;
import java.util.Collections;
import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Test;
import static org.junit.Assert.*;

public class EnglishAudioTest {
    @Test public void requiresSpeechEvidenceForEverySource() throws Exception {
        JSONObject legacy=new JSONObject().put("name","English 4K").put("provider_id","a").put("url","https://example.org/one");
        JSONObject tag=new JSONObject(legacy.toString()).put("audio_language","en");
        JSONObject english=new JSONObject(tag.toString()).put("audio_verification","speech");
        JSONObject other=new JSONObject(english.toString()).put("audio_language","fr");
        JSONArray offers=new JSONArray().put(legacy).put(tag).put(other).put(english);
        assertEquals(Collections.singletonList(english),EnglishAudio.streams(offers));
        assertTrue(EnglishAudio.streams(null).isEmpty());
        assertFalse(EnglishAudio.verified(english.put("_web",true)));
    }

    @Test public void oldOrUnreadyProxiesCannotStartAComparison() throws Exception {
        JSONObject status=new JSONObject().put("api_version",1);
        assertThrows(IOException.class,()->EnglishAudio.requireProxy(status));
        status.put("features",new JSONObject().put("english_audio",1));
        status.put("speech_ready",false);
        assertThrows(IOException.class,()->EnglishAudio.requireProxy(status));
        status.put("speech_ready",true);
        EnglishAudio.requireProxy(status);
    }

    @Test public void playerAcceptsOnlyEnglishOrASingleVerifiedUnlabelledTrack(){
        for(String tag:Arrays.asList("eng","en","en-GB","en_US","en-AU",null,"und",""))
            assertTrue(String.valueOf(tag),EnglishAudio.track(tag,1));
        for(String tag:Arrays.asList("es","uk","spa","de","fr-CA","mul","unknown","enough"))
            assertFalse(tag,EnglishAudio.track(tag,1));
        assertFalse(EnglishAudio.track("en",2));
        assertFalse(EnglishAudio.track(null,2));
        assertFalse(EnglishAudio.track("en",0));
    }
}
