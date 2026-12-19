package uk.kmay.media;

import android.view.*;
import android.widget.*;
import androidx.recyclerview.widget.RecyclerView;
import org.json.*;
import org.junit.Test;
import static org.junit.Assert.*;
import java.util.*;
import java.util.function.BooleanSupplier;

/** The Home and Discover billboard and its trailer, offline: the trailer lookup is replaced by the open-film HLS stream. */
public class BillboardDeviceTest {
    @org.junit.After public void cleanUp(){BrowserDeviceTest.forgetFixtures();}
    final BrowserDeviceTest support=new BrowserDeviceTest();
    final android.app.Instrumentation device=support.device;
    static final String TRAILER="https://test-streams.mux.dev/x36xhzz/x36xhzz.m3u8";
    JSONObject film()throws Exception{return new JSONObject().put("id","open:fixture").put("type","movie").put("name","Fixture film").put("year","2024").put("runtime","101 min").put("imdbRating","7.4").put("_direct","https://example.invalid/test.mp4").put("description","A synopsis for the billboard.");}
    /** Home with only My list (the fixture film) and Open films (Big Buck Bunny), which need no network. */
    MainActivity home()throws Exception{
        JSONArray hidden=new JSONArray();for(String row:BrowserScreen.HOME_ROWS)if(!row.equals("My list")&&!row.equals("Open films"))hidden.put(row);
        MainActivity a=support.launch(new JSONArray().put(film()));
        device.runOnMainSync(()->{a.prefs.edit().putString("hiddenRows",hidden.toString()).commit();device.setInTouchMode(false);
            a.trailer.source=(item,found)->found.url(item.optString("id").equals("open:bbb")?TRAILER:null);a.home();});
        device.waitForIdleSync();return a;
    }
    void waitFor(String what,long ms,BooleanSupplier check)throws Exception{
        long end=System.currentTimeMillis()+ms;boolean[] ok={false};
        while(System.currentTimeMillis()<end){device.runOnMainSync(()->ok[0]=check.getAsBoolean());if(ok[0])return;Thread.sleep(100);}
        fail("Timed out waiting for "+what);
    }
    static View poster(MainActivity a,int rail){RecyclerView list=a.browser.rails.get(rail);return list.findViewHolderForAdapterPosition(0).itemView;}
    static void focus(View v){assertTrue("Poster focus: touch="+v.isInTouchMode()+" shown="+v.isShown()+" size="+v.getWidth()+"x"+v.getHeight()+" focusable="+v.isFocusable()+" attached="+v.isAttachedToWindow(),v.requestFocus());}
    static boolean within(View v,View ancestor){return Billboard.within(v,ancestor);}

    @Test public void billboardFollowsFocusAndPlaysTheTrailer()throws Exception{
        MainActivity a=home();
        try{
            Billboard[] board={null};View[] bbb={null};
            device.runOnMainSync(()->{board[0]=a.browser.billboard;assertNotNull(board[0]);assertTrue(board[0].expanded);
                assertEquals("Fixture film",board[0].name.getText().toString());assertEquals("TONIGHT, ON KMAY",board[0].eyebrow.getText().toString());
                assertEquals(View.VISIBLE,board[0].actionsScroll.getVisibility());assertNotNull(BrowserDeviceTest.find(board[0].frame,"Play"));});
            support.screenshot("billboard-featured");
            // Poster focus: the billboard shows that title at once and becomes compact; tiles have no captions.
            device.runOnMainSync(()->focus(poster(a,0)));
            Thread.sleep(500);
            device.runOnMainSync(()->{Billboard b=board[0];assertFalse(b.expanded);assertEquals("Fixture film",b.name.getText().toString());assertEquals("FILM",b.eyebrow.getText().toString());
                assertTrue(b.meta.getText().toString().contains("2024"));assertEquals(View.GONE,b.actionsScroll.getVisibility());assertEquals(b.compactHeight,b.frame.getHeight());
                assertEquals(View.GONE,((BrowserScreen.Poster)a.browser.rails.get(0).getChildViewHolder(poster(a,0))).title.getVisibility());
                assertFalse(a.trailer.revealed);});
            device.sendKeyDownUpSync(KeyEvent.KEYCODE_DPAD_DOWN);
            long focused=System.currentTimeMillis();
            device.runOnMainSync(()->{bbb[0]=a.getCurrentFocus();assertEquals("Big Buck Bunny",board[0].name.getText().toString());});
            Thread.sleep(600);
            // The focused row sits right under the billboard.
            device.runOnMainSync(()->{View section=board[0].section(bbb[0]);assertEquals(section.getTop(),board[0].rows.getScrollY());});
            support.screenshot("billboard-row");
            waitFor("the trailer to fade in",20000,()->a.trailer.revealed&&a.trailer.player!=null&&a.trailer.player.isPlaying()&&a.trailer.view.getAlpha()>.95f);
            assertTrue("Trailer started before three seconds",System.currentTimeMillis()-focused>=2900);
            // The sound ramps up over about a second.
            Thread.sleep(1000);device.runOnMainSync(()->{assertTrue(within(a.trailer.view,board[0].artBox));assertEquals(Trailer.VOLUME,a.trailer.player.getVolume(),.02f);});
            support.screenshot("billboard-trailer");
            // Moving away silences it at once and shows the featured title again.
            device.sendKeyDownUpSync(KeyEvent.KEYCODE_DPAD_LEFT);
            device.runOnMainSync(()->{assertTrue(a.nav.hasFocus());assertFalse(a.trailer.revealed);assertTrue(a.trailer.player==null||!a.trailer.player.isPlaying()&&a.trailer.player.getVolume()==0);
                assertEquals("Fixture film",board[0].name.getText().toString());});
            // Up from the first row returns to the billboard's buttons.
            device.runOnMainSync(()->focus(poster(a,0)));Thread.sleep(300);
            device.sendKeyDownUpSync(KeyEvent.KEYCODE_DPAD_UP);Thread.sleep(400);
            device.runOnMainSync(()->{View f=a.getCurrentFocus();assertTrue(f instanceof Button&&((Button)f).getText().toString().equals("Play"));assertTrue(board[0].expanded);assertEquals(board[0].expandedHeight,board[0].frame.getHeight());});
            // Into details: the same trailer carries on in the details hero.
            device.runOnMainSync(()->assertTrue(bbb[0].requestFocus()));
            waitFor("the trailer again",20000,()->a.trailer.revealed&&a.trailer.player!=null&&a.trailer.player.isPlaying());
            Object[] player={null};long[] position={0};
            device.runOnMainSync(()->{player[0]=a.trailer.player;position[0]=a.trailer.player.getCurrentPosition();});
            device.sendKeyDownUpSync(KeyEvent.KEYCODE_DPAD_CENTER);device.waitForIdleSync();
            device.runOnMainSync(()->{assertEquals("details",a.page);assertSame(player[0],a.trailer.player);assertTrue(a.trailer.player.isPlaying());
                assertTrue(a.trailer.player.getCurrentPosition()>=position[0]);assertTrue(within(a.trailer.view,a.browser.detailHero));assertEquals(1f,a.trailer.view.getAlpha(),.01f);});
            Thread.sleep(800);support.screenshot("billboard-details-trailer");
            // Back: the same poster has focus and the trailer is still the same one.
            device.sendKeyDownUpSync(KeyEvent.KEYCODE_BACK);device.waitForIdleSync();Thread.sleep(300);
            device.runOnMainSync(()->{assertEquals("home",a.page);assertSame(bbb[0],a.getCurrentFocus());assertSame(player[0],a.trailer.player);assertTrue(within(a.trailer.view,board[0].artBox));});
            // Back while browsing goes to the top first, then to the usual exit question.
            device.sendKeyDownUpSync(KeyEvent.KEYCODE_BACK);Thread.sleep(400);
            device.runOnMainSync(()->{assertTrue(board[0].expanded);assertTrue(board[0].actionsFocused());});
            // Leaving the app frees the decoder.
            device.runOnMainSync(()->{device.callActivityOnPause(a);assertNull(a.trailer.player);device.callActivityOnResume(a);});
        }finally{device.runOnMainSync(a::finish);}
    }
    @Test public void fullPlaybackAndSettingsControlTheTrailer()throws Exception{
        MainActivity a=home();
        try{
            device.runOnMainSync(()->focus(poster(a,1)));
            waitFor("the trailer",20000,()->a.trailer.revealed&&a.trailer.player!=null);
            // Full playback releases the preview first: one decoder only.
            device.runOnMainSync(()->a.browser.start(a.openFilms().get(0),false,true));
            support.waitForPlayback(a);
            device.runOnMainSync(()->{assertNull(a.trailer.player);a.closePlayer();a.settings();
                View option=BrowserDeviceTest.find(a.root,"Trailer previews: with sound");assertNotNull(option);option.performClick();
                assertEquals("muted",a.prefs.getString("trailers",""));assertNotNull(BrowserDeviceTest.find(a.root,"Trailer previews: muted"));
                BrowserDeviceTest.find(a.root,"Trailer previews: muted").performClick();assertEquals("off",a.prefs.getString("trailers",""));a.home();});
            device.waitForIdleSync();
            device.runOnMainSync(()->focus(poster(a,1)));
            Thread.sleep(4000);
            device.runOnMainSync(()->{assertFalse(a.trailer.revealed);assertNull(a.trailer.player);});
            // Muted previews play silently.
            device.runOnMainSync(()->{a.prefs.edit().putString("trailers","muted").commit();a.home();});device.waitForIdleSync();
            device.runOnMainSync(()->focus(poster(a,1)));
            waitFor("a muted trailer",20000,()->a.trailer.revealed&&a.trailer.player!=null&&a.trailer.player.isPlaying());
            Thread.sleep(1200);device.runOnMainSync(()->assertEquals(0f,a.trailer.player.getVolume(),.001f));
        }finally{device.runOnMainSync(a::finish);}
    }
    @Test public void backReturnsToTheSamePosterInALongRow()throws Exception{
        // Back used to rebind every row, which could hand the focused view another title.
        JSONArray saved=new JSONArray();for(int i=1;i<=6;i++)saved.put(film().put("id","open:fixture"+i).put("name","Fixture "+i));
        JSONArray hidden=new JSONArray();for(String row:BrowserScreen.HOME_ROWS)if(!row.equals("My list"))hidden.put(row);
        MainActivity a=support.launch(saved);
        try{
            device.runOnMainSync(()->{a.prefs.edit().putString("hiddenRows",hidden.toString()).commit();device.setInTouchMode(false);a.trailer.source=(item,found)->found.url(null);a.home();});
            device.waitForIdleSync();
            device.runOnMainSync(()->focus(poster(a,0)));
            device.sendKeyDownUpSync(KeyEvent.KEYCODE_DPAD_RIGHT);device.sendKeyDownUpSync(KeyEvent.KEYCODE_DPAD_RIGHT);device.waitForIdleSync();
            View[] third={null};
            device.runOnMainSync(()->{third[0]=a.getCurrentFocus();assertEquals("Fixture 3",a.browser.billboard.name.getText().toString());});
            device.sendKeyDownUpSync(KeyEvent.KEYCODE_DPAD_CENTER);device.waitForIdleSync();
            device.runOnMainSync(()->{assertEquals("details",a.page);assertEquals("Fixture 3",a.selected.optString("name"));});
            device.sendKeyDownUpSync(KeyEvent.KEYCODE_BACK);device.waitForIdleSync();Thread.sleep(300);
            device.runOnMainSync(()->{View f=a.getCurrentFocus();RecyclerView rail=a.browser.rails.get(0);
                assertSame(third[0],f);assertEquals(2,rail.getChildAdapterPosition(f));assertEquals("Fixture 3",a.browser.billboard.name.getText().toString());});
        }finally{device.runOnMainSync(a::finish);}
    }
    @Test public void discoverShowsTheNumberOneShowAndChartPositions()throws Exception{
        MainActivity a=support.launch(new JSONArray());
        try{
            device.runOnMainSync(()->{
                device.setInTouchMode(false);a.trailer.source=(item,found)->found.url(null);
                List<CatalogRepository.Catalog> lists=new ArrayList<>(Arrays.asList(CatalogRepository.topTen("series"),CatalogRepository.topTen("movie")));
                for(String[] s:CatalogRepository.SERVICES){lists.add(CatalogRepository.trending(s[0],"series",s[1]));lists.add(CatalogRepository.trending(s[0],"movie",s[1]));}
                for(CatalogRepository.Catalog c:lists){List<JSONObject> items=new ArrayList<>();
                    for(int i=1;i<=3;i++)try{items.add(new JSONObject().put("id","tt000000"+i+c.id.length()).put("type",c.type).put("name",c.name+" "+i).put("description","Chart fixture").put("year","2026"));}catch(JSONException e){throw new RuntimeException(e);}
                    a.browser.cache.put(c.url("","",0),items);a.browser.cachedAt.put(c.url("","",0),System.currentTimeMillis());}
                a.browser.discover();
                Billboard b=a.browser.billboard;assertNotNull(b);assertEquals(BrowserScreen.TOP_SHOW,b.eyebrow.getText().toString());assertEquals("Top 10 shows 1",b.name.getText().toString());
                assertNotNull(BrowserDeviceTest.find(b.frame,"Discover"));
            });
            device.waitForIdleSync();
            device.runOnMainSync(()->{View first=poster(a,0);assertTrue(first.requestFocus());assertEquals("1",((BrowserScreen.Poster)a.browser.rails.get(0).getChildViewHolder(first)).rank.getText().toString());});
            Thread.sleep(400);
            device.runOnMainSync(()->{Billboard b=a.browser.billboard;assertEquals("NO. 1 IN THE UK TODAY  ·  SERIES",b.eyebrow.getText().toString());assertFalse(b.expanded);});
            support.screenshot("discover-billboard-row");
        }finally{device.runOnMainSync(a::finish);}
    }
}
