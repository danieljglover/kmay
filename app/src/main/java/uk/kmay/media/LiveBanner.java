package uk.kmay.media;

import android.graphics.Typeface;
import android.text.TextUtils;
import android.view.*;
import android.widget.*;
import com.bumptech.glide.Glide;
import org.json.JSONObject;
import java.text.SimpleDateFormat;
import java.util.*;

/** Sky-style mini guide over live playback: number, logo, now (with progress) and next. Up/Down browse other
 *  channels' now/next without switching; Select tunes the browsed channel; digits tune by number. */
final class LiveBanner {
    final MainActivity a;final LiveScreen live;
    LinearLayout panel;ImageView logo;TextView channel,now,next,typed;ProgressBar progress;
    LiveGrid.Row row;String digits="";
    final SimpleDateFormat clock=new SimpleDateFormat("HH:mm",Locale.getDefault());
    final Runnable hide=this::hide,tune=this::tuneDigits;
    LiveBanner(MainActivity a,LiveScreen live){this.a=a;this.live=live;}
    boolean visible(){return panel!=null&&panel.getParent()!=null&&panel.getVisibility()==View.VISIBLE;}
    List<LiveGrid.Row> order(){return live.shown.isEmpty()?live.rows:live.shown;}
    void attach(FrameLayout frame){
        if(panel!=null&&panel.getParent()==frame)return;
        panel=a.row();panel.setPadding(a.dp(24),a.dp(14),a.dp(24),a.dp(14));panel.setBackground(a.style.surface(TvStyle.SCRIM,0,TvStyle.RADIUS));panel.setVisibility(View.GONE);
        logo=new ImageView(a);logo.setScaleType(ImageView.ScaleType.FIT_CENTER);panel.addView(logo,new LinearLayout.LayoutParams(a.dp(72),a.dp(44)));
        LinearLayout text=a.column();text.setPadding(a.dp(18),0,0,0);panel.addView(text,new LinearLayout.LayoutParams(0,-2,1));
        channel=a.text("",13,TvStyle.SECONDARY);text.addView(channel);
        now=a.text("",19,MainActivity.INK);now.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));now.setMaxLines(1);now.setEllipsize(TextUtils.TruncateAt.END);text.addView(now);
        progress=new ProgressBar(a,null,android.R.attr.progressBarStyleHorizontal);progress.setMax(1000);progress.setProgressTintList(android.content.res.ColorStateList.valueOf(TvStyle.ACCENT));text.addView(progress,new LinearLayout.LayoutParams(a.dp(320),a.dp(4)));
        next=a.text("",13,TvStyle.META);next.setMaxLines(1);next.setEllipsize(TextUtils.TruncateAt.END);text.addView(next);
        typed=a.text("",28,MainActivity.INK);typed.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));typed.setPadding(a.dp(18),0,0,0);panel.addView(typed);
        FrameLayout.LayoutParams lp=new FrameLayout.LayoutParams(-1,-2,Gravity.BOTTOM);lp.setMargins(a.dp(48),0,a.dp(48),a.dp(32));frame.addView(panel,lp);
    }
    /** Shows a channel for four seconds (longer while the viewer is browsing). */
    void show(LiveGrid.Row value){
        PlayerScreen p=a.playback;if(p==null||p.frame==null||value==null||p.docked)return;
        attach(p.frame);row=value;panel.setVisibility(View.VISIBLE);refresh();
        live.need(Collections.singletonList(row),LiveGrid.floor(LiveScreen.now()),LiveScreen.now()+1);
        a.handler.removeCallbacks(hide);a.handler.postDelayed(hide,digits.isEmpty()?4000:6000);
    }
    void refresh(){
        if(!visible()||row==null)return;long t=LiveScreen.now();JSONObject current=live.cache.at(row.id,t),following=live.cache.after(row.id,current==null?t:current.optLong("start"));
        channel.setText(row.label()+(live.playing!=null&&row.is(live.playing.optString("id"))?"  ·  Watching":"  ·  Select to watch"));
        now.setText(current==null?"No programme information":current.optString("title")+(current.optString("episode").isEmpty()?"":"  ·  "+current.optString("episode")));
        progress.setVisibility(current==null?View.INVISIBLE:View.VISIBLE);if(current!=null)progress.setProgress((int)((t-current.optLong("start"))*1000/Math.max(1,current.optLong("end")-current.optLong("start"))));
        next.setText(following==null?"":"Next  "+clock.format(new Date(following.optLong("start")*1000))+"  "+following.optString("title"));
        typed.setText(digits);
        if(row.logo.isEmpty())Glide.with(a).clear(logo);else Glide.with(a).load(live.proxied(row.logo)).into(logo);
    }
    void hide(){a.handler.removeCallbacks(hide);a.handler.removeCallbacks(tune);digits="";if(panel!=null)panel.setVisibility(View.GONE);}
    void browse(int direction){List<LiveGrid.Row> rows=order();if(rows.isEmpty())return;int i=rows.indexOf(row);if(i<0)i=0;show(rows.get(((i+direction)%rows.size()+rows.size())%rows.size()));}
    void digit(int d){digits+=d;a.handler.removeCallbacks(tune);int i=LiveGrid.number(order(),Integer.parseInt(digits));if(i>=0)show(order().get(i));else if(row!=null)show(row);if(digits.length()>=4)tuneDigits();else a.handler.postDelayed(tune,1500);}
    void tuneDigits(){a.handler.removeCallbacks(tune);if(digits.isEmpty())return;digits="";select();}
    void select(){LiveGrid.Row chosen=row;hide();if(chosen==null)return;if(live.playing!=null&&chosen.is(live.playing.optString("id")))return;live.tune(chosen.json,"channel",false);}
    /** Remote keys while live video is full screen and its controls are hidden. */
    boolean key(KeyEvent e){
        int k=e.getKeyCode();boolean down=e.getAction()==KeyEvent.ACTION_DOWN;
        if(k>=KeyEvent.KEYCODE_0&&k<=KeyEvent.KEYCODE_9){if(down&&e.getRepeatCount()==0){if(!visible())show(live.playingRow());digit(k-KeyEvent.KEYCODE_0);}return true;}
        boolean confirm=k==KeyEvent.KEYCODE_DPAD_CENTER||k==KeyEvent.KEYCODE_ENTER;
        if(!visible()){if(confirm||k==KeyEvent.KEYCODE_DPAD_UP||k==KeyEvent.KEYCODE_DPAD_DOWN||k==KeyEvent.KEYCODE_INFO){if(down&&e.getRepeatCount()==0)show(live.playingRow());return true;}return false;}
        if(k==KeyEvent.KEYCODE_DPAD_UP||k==KeyEvent.KEYCODE_DPAD_DOWN){if(down)browse(k==KeyEvent.KEYCODE_DPAD_UP?-1:1);return true;}
        if(confirm){if(down&&e.getRepeatCount()==0)select();return true;}
        hide();return false;
    }
}
