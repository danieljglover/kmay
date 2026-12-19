package uk.kmay.media;

import android.animation.ValueAnimator;
import android.app.ActivityManager;
import android.content.Context;
import android.graphics.Matrix;
import android.graphics.SurfaceTexture;
import android.net.Uri;
import android.view.*;
import android.widget.FrameLayout;
import androidx.media3.common.*;
import androidx.media3.datasource.DefaultHttpDataSource;
import androidx.media3.exoplayer.*;
import androidx.media3.exoplayer.source.ProgressiveMediaSource;
import org.json.JSONObject;
import java.util.*;

/** The one trailer preview, shared by the Home/Discover billboard and the details hero. After a title has had focus
 *  for three seconds its trailer fades in over the artwork; moving on stops it. One player and one TextureView move
 *  between hosts, and the SurfaceTexture is kept while the view changes page, so a trailer carries on into details
 *  without restarting. Only one decoder exists at a time: full playback releases this player first. */
@androidx.annotation.OptIn(markerClass = androidx.media3.common.util.UnstableApi.class)
final class Trailer implements TextureView.SurfaceTextureListener {
    interface Found {void url(String url);}
    /** Finds a playable trailer URL for a title, or null. Tests replace the proxy lookup. */
    interface Source {void find(JSONObject item,Found found);}
    static final long LOOKUP=800,PREPARE=1500,REVEAL=3000,GIVE_UP=13000;
    static final float VOLUME=.8f;
    final MainActivity a;
    final Source proxy=this::lookup;
    Source source=proxy;
    ExoPlayer player;
    TextureView view;
    SurfaceTexture texture;
    Surface surface;
    FrameLayout host;
    String key="",url;
    int ticket;
    long since;
    boolean rendered,revealed,ended,orphaned,paused,unsupported;
    ValueAnimator volume;
    final Set<String> failed=new HashSet<>();
    /** Lookups this session, "" when a title has no trailer. */
    final Map<String,String> found=new LinkedHashMap<String,String>(16,.75f,true){protected boolean removeEldestEntry(Map.Entry<String,String> e){return size()>64;}};

    Trailer(MainActivity a){this.a=a;}

    String mode(){return a.prefs.getString("trailers","sound");}
    boolean enabled(){return !mode().equals("off")&&(source!=proxy||a.prefs.getBoolean("proxyEnabled",false)&&!unsupported);}
    boolean showing(JSONObject item){return item!=null&&LibraryStore.key(item).equals(key)&&revealed&&!ended;}

    /** Show this title's trailer in host at index (above the artwork, under the shades). The same title carries on. */
    void attach(FrameLayout host,int index,JSONObject item){
        if(!enabled()){stop();return;}
        String k=LibraryStore.key(item);
        // The same title (details' second render, or the billboard after Back) keeps its timers and picture.
        if(k.equals(key)){adopt(host,index);return;}
        stop();key=k;since=System.currentTimeMillis();int t=ticket;
        place(host,index);
        if(failed.contains(k))return;
        a.handler.postDelayed(()->{if(t!=ticket)return;source.find(item,u->{if(t!=ticket||u==null)return;url=u;a.handler.postDelayed(()->prepare(t),Math.max(0,since+PREPARE-System.currentTimeMillis()));});},LOOKUP);
        a.handler.postDelayed(()->{if(t==ticket)reveal();},REVEAL);
        // A trailer that can't start within ten seconds of the reveal time is dropped quietly.
        a.handler.postDelayed(()->{if(t==ticket&&!revealed)stop();},GIVE_UP);
    }
    /** Move the video view into a new host; its kept SurfaceTexture means the picture continues. */
    void adopt(FrameLayout host,int index){
        place(host,index);
        if(revealed&&!ended&&player!=null){view.animate().cancel();view.setAlpha(1);if(!paused&&a.hasWindowFocus()){player.play();ramp();}}
    }
    void place(FrameLayout host,int index){
        this.host=host;orphaned=false;
        if(view==null){view=new TextureView(a);view.setSurfaceTextureListener(this);view.setAlpha(0);view.addOnLayoutChangeListener((v,l,t,r,b,ol,ot,or,ob)->crop());}
        if(view.getParent()==host)return;
        if(view.getParent()!=null)((ViewGroup)view.getParent()).removeView(view);
        host.addView(view,Math.min(index,host.getChildCount()),new FrameLayout.LayoutParams(-1,-1));
    }
    void prepare(int t){
        if(t!=ticket||url==null||host==null)return;
        if(player==null)create();
        rendered=false;
        DefaultHttpDataSource.Factory http=new DefaultHttpDataSource.Factory().setUserAgent("Mozilla/5.0 KMay/1.0").setAllowCrossProtocolRedirects(true).setConnectTimeoutMs(8000).setReadTimeoutMs(10000);
        String proxyUrl=a.prefs.getString("proxyUrl","");
        // The media server wants its token; nobody else gets it.
        if(!proxyUrl.isEmpty()&&url.startsWith(proxyUrl+"/"))http.setDefaultRequestProperties(Collections.singletonMap("Authorization","Bearer "+a.prefs.getString("proxyToken","")));
        MediaItem item=new MediaItem.Builder().setUri(Uri.parse(url)).build();
        player.setMediaSource(url.contains(".m3u8")?new androidx.media3.exoplayer.hls.HlsMediaSource.Factory(http).createMediaSource(item):new ProgressiveMediaSource.Factory(http).createMediaSource(item));
        player.setVolume(0);player.setPlayWhenReady(false);player.prepare();
    }
    void create(){
        DefaultLoadControl load=new DefaultLoadControl.Builder().setBufferDurationsMs(2500,10000,1000,2000).setTargetBufferBytes(6*1024*1024).setPrioritizeTimeOverSizeThresholds(false).setBackBuffer(0,false).build();
        player=new ExoPlayer.Builder(a,new DefaultRenderersFactory(a).setEnableDecoderFallback(true)).setLoadControl(load).build();
        player.setAudioAttributes(new AudioAttributes.Builder().setUsage(C.USAGE_MEDIA).setContentType(C.AUDIO_CONTENT_TYPE_MOVIE).build(),true);
        player.setRepeatMode(Player.REPEAT_MODE_OFF);
        if(surface!=null)player.setVideoSurface(surface);
        player.addListener(new Player.Listener(){
            @Override public void onRenderedFirstFrame(){rendered=true;reveal();}
            @Override public void onVideoSizeChanged(VideoSize size){crop();}
            @Override public void onPlaybackStateChanged(int state){if(state==Player.STATE_ENDED)finish(false);}
            @Override public void onPlayerError(PlaybackException error){android.util.Log.w("KMayTrailer","trailer failed "+error.getErrorCodeName());finish(true);}
        });
    }
    /** Fade in once the title has had focus for three seconds and the first frame is ready. */
    void reveal(){
        if(revealed||!rendered||player==null||host==null||!host.isAttachedToWindow()||System.currentTimeMillis()-since<REVEAL-50)return;
        if(a.playback!=null||!a.hasWindowFocus()||!enabled())return;
        revealed=true;paused=false;player.play();
        view.animate().cancel();view.animate().alpha(1).setDuration(600).start();ramp();
        Format video=player.getVideoFormat(),audio=player.getAudioFormat();
        android.util.Log.i("KMayTrailer","REVEAL key="+key+" after="+(System.currentTimeMillis()-since)+"ms video="+(video==null?"none":video.width+"x"+video.height+" "+video.sampleMimeType)+" audio="+(audio==null?"none":audio.sampleMimeType+" "+audio.channelCount+"ch"));
    }
    void ramp(){
        if(volume!=null)volume.cancel();
        float target=mode().equals("sound")?VOLUME:0;float from=player==null?0:player.getVolume();
        volume=ValueAnimator.ofFloat(from,target);volume.setDuration(900);volume.addUpdateListener(v->{if(player!=null)player.setVolume((float)v.getAnimatedValue());});volume.start();
    }
    /** The trailer ended or failed: back to the artwork, and no replay until the title is focused again. */
    void finish(boolean error){
        if(error)failed.add(key);
        ended=true;ticket++;if(volume!=null)volume.cancel();
        if(view!=null){view.animate().cancel();view.animate().alpha(0).setDuration(error?180:400).withEndAction(()->{if(ended&&player!=null)player.stop();}).start();}
        else if(player!=null)player.stop();
    }
    /** Focus moved on: silence at once, fade the picture out and free the decoder. */
    void stop(){
        ticket++;key="";url=null;rendered=revealed=ended=paused=false;
        if(volume!=null)volume.cancel();
        if(player!=null){player.setVolume(0);player.stop();player.clearMediaItems();}
        if(view!=null){view.animate().cancel();view.animate().alpha(0).setDuration(180).start();}
    }
    /** The page is being replaced. A host on the next page (the same title in details, or back from it) adopts the
     *  view in this same task; otherwise the player is released. */
    void orphan(){
        if(view==null&&player==null)return;
        orphaned=true;host=null;
        if(view!=null&&view.getParent()!=null)((ViewGroup)view.getParent()).removeView(view);
        a.handler.post(()->{if(orphaned)release();});
    }
    /** Full playback, leaving the app or no host: free everything. */
    void release(){
        ticket++;key="";url=null;rendered=revealed=ended=paused=orphaned=false;host=null;
        if(volume!=null){volume.cancel();volume=null;}
        if(player!=null){player.release();player=null;}
        if(view!=null){view.animate().cancel();if(view.getParent()!=null)((ViewGroup)view.getParent()).removeView(view);view.setSurfaceTextureListener(null);view=null;}
        if(surface!=null){surface.release();surface=null;}
        if(texture!=null){texture.release();texture=null;}
    }
    /** Dialogs and system overlays take window focus: pause quietly, carry on after. */
    void windowFocus(boolean has){
        if(player==null)return;
        if(!has&&player.isPlaying()){paused=true;if(volume!=null)volume.cancel();player.setVolume(0);player.pause();}
        else if(has&&paused){paused=false;if(revealed&&!ended&&host!=null){player.play();ramp();}}
        else if(has)reveal();
    }

    void lookup(JSONObject item,Found result){
        String id=item.optString("id"),k=LibraryStore.key(item);
        if(!id.matches("tt\\d{5,10}")){result.url(null);return;}
        String known=found.get(k);if(known!=null){result.url(known.isEmpty()?null:known);return;}
        boolean small=((ActivityManager)a.getSystemService(Context.ACTIVITY_SERVICE)).isLowRamDevice();
        a.jobs.execute(()->{
            String trailer=null;boolean keep=true;
            try{
                JSONObject r=ProxyClient.request(a,"/v1/trailers/"+id,null);
                JSONObject variants=r.optJSONObject("variants");
                // Lower-memory devices take the 720p encode of the same trailer.
                if(r.optBoolean("available"))trailer=a.prefs.getString("proxyUrl","")+(small&&variants!=null&&variants.has("720p")?variants.optString("720p"):r.optString("url"));
                keep=!r.optBoolean("retry");
            }catch(java.io.FileNotFoundException e){unsupported=true;}
            catch(Exception e){keep=false;}
            String u=trailer;boolean remember=keep;
            a.runOnUiThread(()->{if(remember)found.put(k,u==null?"":u);result.url(u);});
        });
    }

    /** Centre-crop a video into the view, biased up a little to keep faces in frame. */
    void crop(){
        if(view==null||player==null)return;
        VideoSize size=player.getVideoSize();int w=view.getWidth(),h=view.getHeight();
        if(size.width==0||size.height==0||w==0||h==0)return;
        float[] s=crop(w,h,size.width*size.pixelWidthHeightRatio,size.height);
        Matrix m=new Matrix();m.setScale(s[0],s[1],w/2f,h*.4f);view.setTransform(m);
    }
    /** Scale factors for a TextureView of w x h showing a video of vw x vh, so it covers the view without distortion. */
    static float[] crop(int w,int h,float vw,float vh){float s=Math.max(w/vw,h/vh);return new float[]{vw*s/w,vh*s/h};}

    @Override public void onSurfaceTextureAvailable(SurfaceTexture st,int width,int height){
        // Back in a window with a kept texture: hand it to the view, so the decoder's surface never changes.
        if(texture!=null&&texture!=st){view.setSurfaceTexture(texture);return;}
        texture=st;surface=new Surface(st);if(player!=null)player.setVideoSurface(surface);crop();
    }
    @Override public void onSurfaceTextureSizeChanged(SurfaceTexture st,int width,int height){crop();}
    /** Keep the texture while the view moves between pages; release it otherwise. */
    @Override public boolean onSurfaceTextureDestroyed(SurfaceTexture st){
        if(orphaned&&player!=null&&st==texture)return false;
        if(st==texture){if(player!=null)player.clearVideoSurface();if(surface!=null)surface.release();surface=null;texture=null;}
        return true;
    }
    @Override public void onSurfaceTextureUpdated(SurfaceTexture st){}
}
