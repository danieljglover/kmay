package uk.kmay.media;

import android.widget.*;
import androidx.test.platform.app.InstrumentationRegistry;
import org.json.*;
import org.junit.Test;
import static org.junit.Assert.*;

public class ComparisonDeviceTest {
    @org.junit.After public void cleanUp(){BrowserDeviceTest.forgetFixtures();}
    final BrowserDeviceTest support=new BrowserDeviceTest();
    final android.app.Instrumentation device=support.device;
    MainActivity launch(JSONArray saved)throws Exception{return support.launch(saved);}
    void screenshot(String name)throws Exception{support.screenshot(name);}
    void waitForPlayback(MainActivity a)throws Exception{support.waitForPlayback(a);}
    static android.view.View find(android.view.View view,String text){return BrowserDeviceTest.find(view,text);}
    @Test public void fallbackIncludesAnotherStreamFromTheSameProvider()throws Exception{
        MainActivity a=launch(new JSONArray());
        JSONObject first=new JSONObject().put("url","https://example.invalid/one").put("_provider","same");
        JSONObject second=new JSONObject().put("url","https://example.invalid/two").put("_provider","same");
        try{device.runOnMainSync(()->{a.resolved.add(first);a.resolved.add(second);a.attemptedProviders.add("same");a.attemptedStreams.add(first.optString("url"));assertSame(second,a.nextUntestedSource());a.attemptedStreams.add(second.optString("url"));assertNull(a.nextUntestedSource());});}
        finally{device.runOnMainSync(a::finish);}
    }
    static JSONObject source(String id,String name,String state)throws JSONException{return new JSONObject().put("id",id).put("name",name).put("state",state);}
    /** The comparison page as MainActivity.sources(true) builds it, without contacting a server. */
    static void comparisonPage(MainActivity a){a.selected=a.openFilms().get(0);a.videoId="open:bbb";a.videoLabel=a.selected.optString("name");a.shell("sources");a.sourceList=a.column();a.comparison=new ComparisonScreen(a);a.comparison.polling=false;}
    private static JSONObject verifiedClip(String tag)throws JSONException{
        return new JSONObject().put("url","http://127.0.0.1:8799/test/audio/"+tag+".mp4")
                .put("audio_language","en").put("audio_verification","speech");
    }

    @Test public void conflictingAudioStaysMutedAndFallsBackToVerifiedEnglish()throws Exception{
        MainActivity a=launch(new JSONArray());
        JSONObject changed=verifiedClip("spa"),english=verifiedClip("eng");
        PlayerScreen[] rejected={null};
        boolean[] unmuted={false};
        try{
            device.runOnMainSync(()->{
                a.prefs.edit().putBoolean("proxyEnabled",true).commit();
                comparisonPage(a);
                a.automatic=true;
                a.resolved.add(changed);
                a.resolved.add(english);
                a.play(changed);
                rejected[0]=a.playback;
                assertEquals(0f,a.playback.player.getVolume(),0f);
                a.playback.player.addListener(new androidx.media3.common.Player.Listener(){
                    @Override public void onVolumeChanged(float volume){if(volume>0)unmuted[0]=true;}
                });
            });
            boolean[] advanced={false};
            long end=System.currentTimeMillis()+15000;
            while(!advanced[0]&&System.currentTimeMillis()<end){
                Thread.sleep(100);
                device.runOnMainSync(()->advanced[0]=a.playback!=null&&a.playback.stream==english
                        &&a.playback.player!=null&&a.playback.player.getCurrentPosition()>500);
            }
            device.runOnMainSync(()->{
                assertTrue("Conflicting track was not rejected",rejected[0].audioRejected);
                assertFalse("Conflicting audio was unmuted",unmuted[0]);
                assertTrue("English fallback failed to advance",advanced[0]);
                assertEquals(1f,a.playback.player.getVolume(),0f);
            });
        }finally{device.runOnMainSync(a::finish);}
    }

    @Test public void comparisonProgressCancellationAndNoResults()throws Exception{
        MainActivity a=launch(new JSONArray());
        try{
            assertEquals("Up to 50 s left",ComparisonScreen.remaining(52,false));assertEquals("About 25 s left",ComparisonScreen.remaining(23,true));
            assertEquals("About 17 s left",ComparisonScreen.remaining(17,true));assertEquals("Almost done",ComparisonScreen.remaining(2,true));
            JSONObject pending=new JSONObject().put("state","running").put("elapsed_seconds",8).put("eta_seconds",17).put("working",1)
                .put("best",new JSONObject().put("provider_name","BanglaPlex").put("resolution","1080p").put("sample_mbps",53.2))
                .put("providers",new JSONArray().put(source("one","BanglaPlex","ready").put("working",1).put("rank",1).put("best_resolution","1080p").put("best_mbps",53.2))
                    .put(source("zero","NoirX","ready").put("working",1).put("rank",0).put("best_resolution","1080p").put("best_mbps",6.34))
                    .put(source("two","VidLink","testing").put("streams_total",2).put("test_seconds",8))
                    .put(source("three","Eclipsia","waiting").put("streams_total",3).put("tested",1).put("best_resolution","4K").put("best_mbps",22))
                    .put(source("eight","Rive","resolving")).put(source("nine","Bingr","resolving")).put(source("ten","Dulo","waiting"))
                    .put(source("four","PlavioHD","queued")).put(source("five","Anixio","queued"))
                    .put(source("six","K20 Phim","unavailable").put("tested",2).put("reason","Only 720p").put("best_resolution","720p").put("best_mbps",34))
                    .put(source("seven","LTstream","unavailable")));
            device.runOnMainSync(()->{
                comparisonPage(a);a.comparison.render(pending);
                assertEquals("Finding the best source with English dialogue",a.sourceStatus.getText().toString());
                assertEquals(320,a.comparison.progress.getProgress());
                assertEquals("About 17 s left  ·  4 of 11 checked  ·  2 passed",a.comparison.activity.getText().toString());
                // In progress leads with the speed test, then link searches, and folds the rest into one line.
                // Passed sources follow the server's rank; a slow pass keeps a decimal rather than reading "0 Mbps".
                assertNotNull(find(a.comparison.rows.getChildAt(1),"NoirX"));assertNotNull(find(a.root,"6.3 Mbps"));
                assertNotNull(find(a.comparison.rows.getChildAt(4),"VidLink"));assertNotNull(find(a.comparison.rows.getChildAt(5),"Rive"));
                assertNotNull(find(a.root,"+1 more  ·  Dulo"));
                assertEquals("Play best so far  ·  1080p  ·  53 Mbps",a.comparison.finish.getText().toString());
                for(String text:new String[]{"PASSED","IN PROGRESS","QUEUED","NOT USABLE","Testing speed","Waiting for its turn  ·  1 of 3 tested","PlavioHD, Anixio","Only 720p","No video links","4K"})
                    assertNotNull("Missing "+text,find(a.root,text));
                // A source below 1080p shows only its reason, not a speed that suggests it could win.
                assertNull(find(a.root,"720p"));
            });
            screenshot("comparison-progress");
            device.runOnMainSync(()->{find(a.root,"Cancel").performClick();assertNull(a.comparison);assertNull(a.playback);assertEquals("details",a.page);});
            Thread.sleep(1100);device.runOnMainSync(()->assertNull(a.playback));
            JSONObject buffering=new JSONObject().put("state","running").put("phase","buffering").put("elapsed_seconds",61).put("eta_seconds",4).put("working",3)
                .put("budget_seconds",60).put("buffer_budget_seconds",20).put("buffer_window_seconds",20).put("buffer_pass",1.5)
                .put("buffer",new JSONArray().put(new JSONObject().put("provider_name","HdHub").put("resolution","1080p").put("state","failed").put("realtime",0.6).put("reason","Video arrives at 0.6× playing speed"))
                    .put(new JSONObject().put("provider_name","ShuttleTV (CineSrc)").put("resolution","1080p").put("state","testing").put("seconds",8))
                    .put(new JSONObject().put("provider_name","VidSrc.su").put("resolution","1080p").put("state","waiting")))
                .put("providers",new JSONArray().put(source("one","HdHub","ready").put("rank",0).put("best_resolution","1080p").put("best_mbps",73)));
            device.runOnMainSync(()->{
                comparisonPage(a);a.comparison.render(buffering);
                assertEquals("Checking the best sources for buffering",a.sourceStatus.getText().toString());
                assertTrue(a.comparison.activity.getText().toString().endsWith("buffer test 2 of 3"));
                for(String text:new String[]{"BUFFER TEST","Video arrives at 0.6× playing speed","0.6×","Downloading the way the player would","Waiting"})
                    assertNotNull("Missing "+text,find(a.root,text));
                assertFalse(a.comparison.finish.isEnabled());
            });
            screenshot("comparison-buffer-test");
            JSONObject stalls=new JSONObject().put("state","complete").put("elapsed_seconds",70).put("buffer_verdict","failed")
                .put("streams",new JSONArray().put(new JSONObject().put("audio_language","en").put("audio_verification","speech").put("provider_id","cinesrc").put("provider_name","ShuttleTV (CineSrc)").put("url","https://example.invalid/slow.m3u8").put("resolution","1080p").put("sample_mbps",72)))
                .put("buffer",new JSONArray().put(new JSONObject().put("provider_name","HdHub").put("state","failed").put("realtime",0.6).put("reason","Segment unavailable (HTTP 404)"))
                    .put(new JSONObject().put("provider_name","ShuttleTV (CineSrc)").put("state","failed").put("realtime",0.9).put("reason","Video arrives at 0.9× playing speed")));
            device.runOnMainSync(()->{
                comparisonPage(a);ComparisonScreen screen=a.comparison;screen.render(stalls);
                // Every tested stream fell behind playback, so nothing starts on its own.
                assertEquals("The best sources keep buffering",a.sourceStatus.getText().toString());
                assertEquals("Fastest tested: ShuttleTV (CineSrc)  ·  video arrives at 0.9× playing speed",screen.activity.getText().toString());
                assertNotNull(find(a.root,"Play anyway"));assertNotNull(find(a.root,"Choose source manually"));
            });
            screenshot("comparison-buffering-sources");
            Thread.sleep(1100);device.runOnMainSync(()->assertNull(a.playback));
            JSONObject lower=new JSONObject().put("state","complete").put("elapsed_seconds",41).put("streams",new JSONArray())
                .put("fallback",new JSONArray().put(new JSONObject().put("audio_language","en").put("audio_verification","speech").put("provider_id","six").put("provider_name","K20 Phim").put("url","https://example.invalid/k20.m3u8").put("resolution","720p").put("sample_mbps",34)))
                .put("providers",new JSONArray().put(source("six","K20 Phim","unavailable").put("reason","Only 720p")));
            device.runOnMainSync(()->{
                comparisonPage(a);a.comparison.render(lower);
                assertEquals("No 1080p source found",a.sourceStatus.getText().toString());
                assertNotNull(find(a.root,"Play best available (720p)"));assertNotNull(find(a.root,"Best available: K20 Phim  ·  720p  ·  34 Mbps"));
                assertNotNull(find(a.root,"Retry comparison"));assertNull(find(a.root,"Play best so far"));
                // Lower quality is offered, never started automatically.
                assertTrue(a.resolved.isEmpty());assertNull(a.playback);
            });
            screenshot("comparison-no-1080p");
            Thread.sleep(1100);device.runOnMainSync(()->assertNull(a.playback));
            JSONObject empty=new JSONObject().put("state","complete").put("streams",new JSONArray());
            device.runOnMainSync(()->{
                comparisonPage(a);a.comparison.render(empty);
                assertEquals("No playable source with verified English dialogue",a.sourceStatus.getText().toString());
                assertNotNull(find(a.root,"Retry comparison"));assertNotNull(find(a.root,"Choose source manually"));assertNull(a.playback);
            });
            screenshot("comparison-no-results");
        }finally{device.runOnMainSync(a::finish);}
    }

    @Test public void liveProxyComparisonAutomaticallyPlays()throws Exception{
        String token=InstrumentationRegistry.getArguments().getString("proxyToken","");
        org.junit.Assume.assumeFalse("Pass proxyToken to run live integration",token.isEmpty());
        MainActivity a=launch(new JSONArray());
        JSONObject title=new JSONObject().put("id","tt0116483").put("type","movie")
            .put("name","Happy Gilmore").put("moviedb_id","9614");
        try{
            device.runOnMainSync(()->{
                a.prefs.edit().putBoolean("proxyEnabled",true).putString("proxyUrl",InstrumentationRegistry.getArguments().getString("proxyUrl","http://127.0.0.1:8788")).putString("proxyToken",token).commit();
                a.browser.start(title,false,true);
                assertNotNull(a.comparison);assertEquals("Finding the best source with English dialogue",a.sourceStatus.getText().toString());
            });
            waitForPlayback(a);
            device.runOnMainSync(()->{assertNull(a.comparison);assertFalse(a.resolved.isEmpty());assertTrue(EnglishAudio.verified(a.playback.stream));assertEquals(1f,a.playback.player.getVolume(),0f);assertTrue(a.resolved.get(0).optDouble("sample_mbps")>0);});
            Thread.sleep(1500);screenshot("comparison-live-autoplay");
            device.runOnMainSync(a::closePlayer);
        }finally{device.runOnMainSync(a::finish);}
    }
    @Test public void discoverySeriesFindsEpisodesThenPlaysThroughProxyStreamTest()throws Exception{
        String token=InstrumentationRegistry.getArguments().getString("proxyToken","");
        org.junit.Assume.assumeFalse("Pass proxyToken to run live integration",token.isEmpty());
        // The UK's No. 1 Netflix show, exactly as the Discover page lists it: a chart entry with no episode list.
        JSONObject top=CatalogRepository.load(CatalogRepository.topTen("series"),"","",0).get(0);
        assertNull(top.optJSONArray("videos"));
        MainActivity a=launch(new JSONArray());
        try{
            JSONObject full=a.searchMetadata(top);
            assertEquals(Net.CATALOG,full.optString("_base"));
            assertFalse("No episodes for "+top.optString("name"),Net.objects(full.optJSONArray("videos")).isEmpty());
            device.runOnMainSync(()->{
                a.prefs.edit().putBoolean("proxyEnabled",true).putString("proxyUrl",InstrumentationRegistry.getArguments().getString("proxyUrl","http://127.0.0.1:8788")).putString("proxyToken",token).commit();
                a.browser.start(full,false,true);
                assertTrue("Episode id "+a.videoId,a.videoId.matches("tt\\d+:\\d+:\\d+"));
                assertNotNull("Stream test did not start",a.comparison);
            });
            long end=System.currentTimeMillis()+120000;boolean[] playing={false};
            while(!playing[0]&&System.currentTimeMillis()<end){device.runOnMainSync(()->playing[0]=a.playback!=null);if(!playing[0])Thread.sleep(250);}
            assertTrue("No tested stream started for "+top.optString("name")+" "+a.videoLabel,playing[0]);
            // A native stream must actually advance; a hosted web player only reports that its page opened.
            boolean[] isNative={false};long[] position={0};long until=System.currentTimeMillis()+45000;
            while(System.currentTimeMillis()<until){
                device.runOnMainSync(()->{isNative[0]=a.playback!=null&&a.playback.player!=null;position[0]=isNative[0]?a.playback.player.getCurrentPosition():0;});
                if(!isNative[0]||position[0]>5000)break;Thread.sleep(500);
            }
            assertTrue("Proxy playback requires a native player",isNative[0]);
            assertTrue("Playback did not advance past 5 s: "+position[0]+" ms",position[0]>5000);
            device.runOnMainSync(()->{assertFalse(a.resolved.isEmpty());JSONObject chosen=a.playback.stream;assertTrue(EnglishAudio.verified(chosen));
                android.util.Log.i("KMayDiscoverTest",top.optString("name")+" "+a.videoLabel+" -> "+chosen.optString("provider_id",chosen.optString("_provider"))+" "+chosen.optDouble("sample_mbps",0)+" Mbps, "+(isNative[0]?"native, at "+position[0]/1000+" s":"hosted player"));});
            screenshot("discover-proxy-playback");
            device.runOnMainSync(a::closePlayer);
        }finally{device.runOnMainSync(a::finish);}
    }
}
