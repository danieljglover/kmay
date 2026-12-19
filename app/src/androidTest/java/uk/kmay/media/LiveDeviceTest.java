package uk.kmay.media;

import android.view.*;
import org.json.*;
import org.junit.Test;
import static org.junit.Assert.*;
import java.util.function.BooleanSupplier;

/** Real API and views, served by tests/live_fixture.py through adb reverse. */
public class LiveDeviceTest {
    final BrowserDeviceTest support=new BrowserDeviceTest();
    final android.app.Instrumentation device=support.device;
    @org.junit.After public void cleanUp(){BrowserDeviceTest.forgetFixtures();}
    MainActivity launch() throws Exception {
        MainActivity a=support.launch(new JSONArray());
        device.runOnMainSync(()->{a.prefs.edit().putBoolean("proxyEnabled",true).putString("proxyUrl","http://127.0.0.1:8799").putString("proxyToken","fixture-token").commit();BrowserDeviceTest.find(a.root,"Live TV").performClick();});
        waitGuide(a);return a;
    }
    void until(String what,BooleanSupplier check)throws Exception{until(what,check,()->"");}
    void until(String what,BooleanSupplier check,java.util.function.Supplier<String> state)throws Exception{for(int i=0;i<150;i++){boolean[] ready={false};device.runOnMainSync(()->ready[0]=check.getAsBoolean());if(ready[0]){device.waitForIdleSync();return;}Thread.sleep(100);}String[] detail={""};device.runOnMainSync(()->detail[0]=state.get());fail(what+" "+detail[0]);}
    void waitGuide(MainActivity a)throws Exception{until("Guide rows and listings did not load",()->{LiveGuide g=a.liveScreen.guide;return g!=null&&!g.rows.isEmpty()&&g.getHeight()>0&&a.liveScreen.cache.has(g.rows.get(0).id,g.start,g.start+LiveGrid.SPAN);});}
    void key(int code){device.sendKeyDownUpSync(code);device.waitForIdleSync();}

    @Test public void lineupGroupsNumbersGenresAndFavouritesByMember()throws Exception {
        MainActivity a=launch();try{
            device.runOnMainSync(()->{LiveGuide g=a.liveScreen.guide;
                assertEquals("Channels without listings are hidden by default",993,g.rows.size());
                assertEquals(101,g.rows.get(0).number);assertEquals("BBC One",g.rows.get(0).name);assertEquals("Entertainment",g.rows.get(0).genre);
                for(int i=1;i<g.rows.size();i++)assertTrue("Guide is in channel-number order",g.rows.get(i-1).number<g.rows.get(i).number);
                LiveGrid.Row main=LiveGrid.find(g.rows,"main-a");assertEquals(401,main.number);assertEquals(2,main.members.size());assertSame(main,LiveGrid.find(g.rows,"main-b"));
                a.liveScreen.toggle("favourites","main-b");a.liveScreen.view=LiveGrid.FAVOURITES;a.liveScreen.filter();
                assertEquals(1,a.liveScreen.guide.rows.size());assertEquals(main.id,a.liveScreen.guide.rows.get(0).id);
                View sports=a.liveScreen.chips.findViewWithTag("Sports");assertNotNull(sports);sports.performClick();
                assertEquals("Sports",a.liveScreen.view);for(LiveGrid.Row r:a.liveScreen.guide.rows)assertEquals("Sports",r.genre);
                View kids=a.liveScreen.chips.findViewWithTag("Kids");kids.performClick();assertEquals("Kids Toons",a.liveScreen.guide.rows.get(0).name);
            });
            support.screenshot("live-genres");
        }finally{device.runOnMainSync(a::finish);}
    }
    @Test public void guideRemoteFocusAndReturn()throws Exception {
        MainActivity a=launch();try{
            long[] time={0,0};
            device.runOnMainSync(()->{assertTrue(a.liveScreen.guide.requestFocus());time[0]=a.liveScreen.guide.time;});
            key(KeyEvent.KEYCODE_DPAD_RIGHT);
            device.runOnMainSync(()->{LiveGuide g=a.liveScreen.guide;assertTrue("Right selects the next programme",g.time>time[0]);assertEquals(0,g.row);time[1]=g.time;});
            key(KeyEvent.KEYCODE_DPAD_DOWN);
            View[] focus={null};
            device.runOnMainSync(()->{LiveGuide g=a.liveScreen.guide;assertEquals(1,g.row);assertEquals("Down keeps the time column",time[1],g.time);focus[0]=a.getCurrentFocus();assertSame(g,focus[0]);
                assertTrue(g.getContentDescription().toString().contains("Kids Toons"));a.liveScreen.saveView();a.shell("liveLoading");a.liveScreen.restore();});
            device.waitForIdleSync();
            device.runOnMainSync(()->{assertEquals("live",a.page);assertSame(focus[0],a.getCurrentFocus());assertEquals(1,a.liveScreen.guide.row);assertEquals(time[1],a.liveScreen.guide.time);});
            support.screenshot("live-guide");
            device.runOnMainSync(()->{assertTrue("Back first returns the guide to now",a.liveScreen.back());assertTrue(a.liveScreen.guide.atNow());assertFalse(a.liveScreen.back());});
        }finally{device.runOnMainSync(a::finish);}
    }
    @Test public void windowShiftsPagesAndNumbersJump()throws Exception {
        MainActivity a=launch();try{
            long[] start={0};int[] visible={0};
            device.runOnMainSync(()->{a.liveScreen.guide.requestFocus();start[0]=a.liveScreen.guide.start;visible[0]=a.liveScreen.guide.visible();});
            for(int i=0;i<4;i++)key(KeyEvent.KEYCODE_DPAD_RIGHT);
            device.runOnMainSync(()->{LiveGuide g=a.liveScreen.guide;assertTrue("The window follows the cursor",g.start>start[0]);assertTrue(g.time>=g.start&&g.time<g.start+LiveGrid.SPAN);});
            key(KeyEvent.KEYCODE_MEDIA_FAST_FORWARD);
            device.runOnMainSync(()->assertEquals(visible[0],a.liveScreen.guide.row));
            key(KeyEvent.KEYCODE_MEDIA_REWIND);
            device.runOnMainSync(()->assertEquals(0,a.liveScreen.guide.row));
            key(KeyEvent.KEYCODE_4);key(KeyEvent.KEYCODE_0);key(KeyEvent.KEYCODE_1);Thread.sleep(1800);device.waitForIdleSync();
            device.runOnMainSync(()->assertEquals(401,a.liveScreen.guide.current().number));
            key(KeyEvent.KEYCODE_DPAD_UP);
            device.runOnMainSync(()->assertTrue(a.liveScreen.guide.current().number<401));
        }finally{device.runOnMainSync(a::finish);}
    }
    @Test public void cancelledQueryCannotReplaceNewScreen()throws Exception {
        MainActivity a=launch();try{
            device.runOnMainSync(()->{a.liveScreen.results("slow");a.settings();});Thread.sleep(3500);device.waitForIdleSync();
            device.runOnMainSync(()->assertEquals("settings",a.page));
        }finally{device.runOnMainSync(a::finish);}
    }
    @Test public void searchFindsChannelsAndProgrammes()throws Exception {
        MainActivity a=launch();try{
            device.runOnMainSync(()->a.liveScreen.results("Late show"));
            until("Programme search results",()->a.liveScreen.status.getText().toString().matches("\\d+ programmes.*"));
            device.runOnMainSync(()->{assertNotNull(BrowserDeviceTest.find(a.root,"‹ Back to guide"));assertTrue(a.liveScreen.back());assertNotNull(a.liveScreen.guide);});
        }finally{device.runOnMainSync(a::finish);}
    }
    @Test public void remindersAreExplicitAndNeverAutoTune()throws Exception {
        MainActivity a=launch();try{
            long now=System.currentTimeMillis()/1000;
            device.runOnMainSync(()->{JSONObject channel=a.liveScreen.guide.rows.get(0).json;a.liveScreen.remind(channel,"channel",now+120,"Upcoming programme");a.liveScreen.checkReminders(now);assertNotNull(a.liveScreen.reminderDialog);assertTrue(a.liveScreen.reminderDialog.isShowing());assertNull(a.playback);assertEquals(0,a.arrayPref("live:reminders").length());a.liveScreen.reminderDialog.getButton(-2).performClick();});
        }finally{device.runOnMainSync(a::finish);}
    }
    @Test public void livePlaybackDoesNotRestoreOrWriteFilmProgress()throws Exception {
        MainActivity a=launch();try{
            device.runOnMainSync(()->{JSONObject channel=LiveGrid.find(a.liveScreen.rows,"fixture-0000").json;a.prefs.edit().putLong("position:live:fixture-0000",90000).commit();a.liveScreen.tune(channel,"channel",false);});
            support.waitForPlayback(a);Thread.sleep(1200);
            device.runOnMainSync(()->{assertTrue(a.playback.stream.optBoolean("live"));assertTrue(a.playback.player.getCurrentPosition()<15000);a.remember(50000,100000);assertEquals(0,a.arrayPref("history").length());a.closePlayer();assertEquals("live",a.page);assertEquals(0,a.arrayPref("history").length());assertEquals(90000,a.prefs.getLong("position:live:fixture-0000",0));
                assertEquals("fixture-0000",a.arrayPref("live:recentOrder").optString(0));});
        }finally{device.runOnMainSync(a::finish);}
    }
    static String kids(ViewGroup g){StringBuilder b=new StringBuilder();for(int i=0;i<g.getChildCount();i++)b.append(g.getChildAt(i).getClass().getSimpleName()).append(g.getChildAt(i).getVisibility()==View.VISIBLE?"":"(hidden)").append(",");return b.toString();}
    int liveSessions()throws Exception{java.net.HttpURLConnection c=(java.net.HttpURLConnection)new java.net.URL("http://127.0.0.1:8799/test/sessions").openConnection();try(java.io.InputStream in=c.getInputStream();java.io.ByteArrayOutputStream out=new java.io.ByteArrayOutputStream()){byte[] b=new byte[1024];for(int n;(n=in.read(b))>0;)out.write(b,0,n);return new JSONObject(out.toString("UTF-8")).getInt("live");}finally{c.disconnect();}}
    @Test public void backDocksThePlayingChannelUnderTheGuideThenReleasesIt()throws Exception {
        MainActivity a=launch();try{
            int before=liveSessions();
            device.runOnMainSync(()->a.liveScreen.tune(LiveGrid.find(a.liveScreen.rows,"fixture-0000").json,"channel",false));
            support.waitForPlayback(a);
            until("Mini guide after tuning",()->a.liveScreen.banner.visible()&&a.liveScreen.banner.row.is("fixture-0000"));
            key(KeyEvent.KEYCODE_DPAD_DOWN);
            device.runOnMainSync(()->{assertTrue(a.liveScreen.banner.visible());assertFalse("Down browses another channel",a.liveScreen.banner.row.is("fixture-0000"));assertEquals("fixture-0000",a.liveScreen.playing.optString("id"));assertEquals("player",a.page);});
            support.screenshot("live-banner");
            key(KeyEvent.KEYCODE_BACK);
            device.runOnMainSync(()->{assertFalse(a.liveScreen.banner.visible());assertFalse(a.playback.docked);});
            key(KeyEvent.KEYCODE_BACK);
            until("Docked preview fits the preview box",()->a.playback!=null&&a.playback.docked&&a.liveScreen.preview.getWidth()>0&&Math.abs(a.playback.playerView.getWidth()-a.liveScreen.preview.getWidth())<=1,
                ()->"page="+a.page+" playback="+(a.playback!=null)+" docked="+(a.playback!=null&&a.playback.docked)+" player="+(a.playback==null?-1:a.playback.playerView.getWidth())+"x"+(a.playback==null?-1:a.playback.playerView.getHeight())+" preview="+a.liveScreen.preview.getWidth()+" attached="+a.liveScreen.preview.isAttachedToWindow()+" rootParent="+(a.root.getParent()==null?"none":a.root.getParent().getClass().getSimpleName())+" playerParentIsFrame="+(a.playback!=null&&a.playback.playerView.getParent()==a.playback.frame)+" lp="+(a.playback==null?"":a.playback.playerView.getLayoutParams().width+"x"+a.playback.playerView.getLayoutParams().height)+" frame="+(a.playback==null?-1:a.playback.frame.getWidth())+" frameAttached="+(a.playback!=null&&a.playback.frame.isAttachedToWindow())+" requested="+(a.playback!=null&&a.playback.playerView.isLayoutRequested())+" children="+(a.playback==null?"":kids(a.playback.frame))+" playerParent="+(a.playback==null||a.playback.playerView.getParent()==null?"none":a.playback.playerView.getParent().getClass().getName()));
            long[] time={0};
            device.runOnMainSync(()->{assertEquals("live",a.page);assertSame(a.liveScreen.guide,a.getCurrentFocus());assertTrue("Guide opens on the playing channel",a.liveScreen.guide.current().is("fixture-0000"));
                assertEquals(androidx.media3.common.Player.STATE_READY,a.playback.player.getPlaybackState());time[0]=a.liveScreen.guide.time;});
            support.screenshot("live-docked");
            key(KeyEvent.KEYCODE_DPAD_RIGHT);
            device.runOnMainSync(()->{assertTrue("Right moves the guide, not the player",a.liveScreen.guide.time>time[0]);assertTrue(a.playback.docked);});
            key(KeyEvent.KEYCODE_DPAD_LEFT);
            key(KeyEvent.KEYCODE_DPAD_CENTER);
            until("Select on the previewed channel returns to full screen",()->a.playback!=null&&!a.playback.docked&&"player".equals(a.page));
            key(KeyEvent.KEYCODE_BACK);key(KeyEvent.KEYCODE_BACK);
            until("Docked again",()->a.playback!=null&&a.playback.docked);
            assertEquals(before+1,liveSessions());
            key(KeyEvent.KEYCODE_BACK);
            device.runOnMainSync(()->{assertNull("Back stops the preview",a.playback);assertEquals("live",a.page);assertSame(a.liveScreen.guide,a.getCurrentFocus());});
            for(int i=0;i<50&&liveSessions()>before;i++)Thread.sleep(100);
            assertEquals("Stopping the preview releases its relay session",before,liveSessions());
            key(KeyEvent.KEYCODE_BACK);
            device.runOnMainSync(()->assertEquals("home",a.page));
        }finally{device.runOnMainSync(a::finish);}
    }
    @Test public void onNowSportsAndSourceManagementLoadFromProxy()throws Exception {
        MainActivity a=launch();try{
            device.runOnMainSync(()->{a.liveScreen.tab="On now";a.liveScreen.show();});
            until("On now tiles",()->a.liveScreen.list!=null&&a.liveScreen.list.getAdapter()!=null&&a.liveScreen.list.getChildCount()>0);
            support.screenshot("live-on-now");
            device.runOnMainSync(()->{a.liveScreen.tab="Sports";a.liveScreen.mode="all";a.liveScreen.show();});
            until("Sports events",()->!a.liveScreen.items.isEmpty());
            device.runOnMainSync(()->{assertEquals("Test United v Example City",a.liveScreen.items.get(0).optString("name"));a.liveScreen.tab="TV guide";LiveSources.show(a.liveScreen);});
            until("Source list",()->BrowserDeviceTest.find(a.root,"Select a source to manage it. Guide feeds do not provide video.")!=null);
            device.runOnMainSync(()->{assertNotNull(BrowserDeviceTest.find(a.root,"Add playlist"));assertNotNull(BrowserDeviceTest.find(a.root,"Countries"));});support.screenshot("live-sources");
        }finally{device.runOnMainSync(a::finish);}
    }
    @Test public void sourceChoicesAndCountriesUseRealApi()throws Exception {
        MainActivity a=launch();try{
            device.runOnMainSync(()->{boolean found=false;for(JSONObject c:a.liveScreen.countries)if(c.optString("code").equals("ie")){found=true;assertTrue(c.optBoolean("pack"));assertFalse(c.optBoolean("enabled"));}assertTrue(found);
                a.liveScreen.chooseSource(LiveGrid.find(a.liveScreen.rows,"main-a").json,"channel");});
            until("Source choices",()->a.liveScreen.loading!=null&&a.liveScreen.loading.getText().toString().startsWith("Choose a source."));
            device.runOnMainSync(()->{assertEquals("liveLoading",a.page);a.liveScreen.restore();assertEquals("live",a.page);});
        }finally{device.runOnMainSync(a::finish);}
    }
    @Test public void missingProxyAndBadTokenHaveRetryStates()throws Exception {
        MainActivity a=launch();try{
            device.runOnMainSync(()->{a.prefs.edit().putString("proxyToken","bad").commit();a.liveScreen.show();});
            until("Token error",()->a.liveScreen.status.getText().toString().contains("incorrect"));
            device.runOnMainSync(()->{a.prefs.edit().putBoolean("proxyEnabled",false).commit();a.liveScreen.show();assertNotNull(BrowserDeviceTest.find(a.root,"Configure server"));});
        }finally{device.runOnMainSync(a::finish);}
    }
}
