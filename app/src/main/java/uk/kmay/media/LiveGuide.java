package uk.kmay.media;

import android.graphics.*;
import android.graphics.drawable.Drawable;
import android.text.TextPaint;
import android.text.TextUtils;
import android.util.LruCache;
import android.view.*;
import android.view.accessibility.AccessibilityEvent;
import com.bumptech.glide.Glide;
import com.bumptech.glide.load.model.GlideUrl;
import com.bumptech.glide.load.model.LazyHeaders;
import com.bumptech.glide.request.target.CustomTarget;
import com.bumptech.glide.request.transition.Transition;
import java.text.SimpleDateFormat;
import java.util.*;

/** Custom-drawn programme grid: one focusable view with an explicit cursor (row, time), so Up/Down keep the
 *  time column and the ruler, now-line and rows always line up. Edges return false, so normal focus search
 *  reaches the genre chips above and the sidebar on the left. Paints are allocated once (no draw allocations). */
final class LiveGuide extends View {
    interface Listener {void focus(LiveGrid.Row row,LiveGrid.Cell cell);void select(LiveGrid.Row row,LiveGrid.Cell cell,boolean watch);void menu(LiveGrid.Row row,LiveGrid.Cell cell);void need(List<LiveGrid.Row> rows,long from,long to);}
    final MainActivity a;final LiveGrid.Cache cache;final Listener listener;
    List<LiveGrid.Row> rows=new ArrayList<>();
    int row=0,top=0;long start=LiveGrid.floor(now()),time=now();
    Set<String> reminders=new HashSet<>();String playing="",digits="";
    final int rowHeight,ruler,column,gap,radius;
    final Paint fill=new Paint(Paint.ANTI_ALIAS_FLAG),stroke=new Paint(Paint.ANTI_ALIAS_FLAG);
    final TextPaint title=new TextPaint(Paint.ANTI_ALIAS_FLAG),name=new TextPaint(Paint.ANTI_ALIAS_FLAG),small=new TextPaint(Paint.ANTI_ALIAS_FLAG),badge=new TextPaint(Paint.ANTI_ALIAS_FLAG);
    final RectF rect=new RectF();final Path marker=new Path();
    final LruCache<String,Drawable> logos=new LruCache<>(64);final Set<String> requested=new HashSet<>();
    final SimpleDateFormat clock=new SimpleDateFormat("HH:mm",Locale.getDefault()),dayFormat=new SimpleDateFormat("EEE d MMM",Locale.getDefault());
    final Runnable typed=this::jump;
    LiveGuide(MainActivity a,LiveGrid.Cache cache,Listener listener){
        super(a);this.a=a;this.cache=cache;this.listener=listener;
        rowHeight=a.dp(48);ruler=a.dp(26);column=a.dp(200);gap=a.dp(2);radius=a.dp(TvStyle.RADIUS);
        setFocusable(true);setFocusableInTouchMode(true);setClickable(true);if(android.os.Build.VERSION.SDK_INT>=26)setDefaultFocusHighlightEnabled(false);
        Typeface medium=Typeface.create("sans-serif-medium",Typeface.NORMAL);
        title.setTypeface(medium);title.setTextSize(a.dp(13));name.setTypeface(medium);name.setTextSize(a.dp(12));small.setTextSize(a.dp(11));badge.setTypeface(medium);badge.setTextSize(a.dp(9));badge.setLetterSpacing(.1f);
        stroke.setStyle(Paint.Style.STROKE);stroke.setStrokeWidth(a.dp(TvStyle.RING_WIDTH));stroke.setColor(TvStyle.RING);
    }
    static long now(){return System.currentTimeMillis()/1000;}
    int visible(){return Math.max(1,(getHeight()-ruler)/rowHeight);}
    LiveGrid.Row current(){return rows.isEmpty()?null:rows.get(Math.min(row,rows.size()-1));}
    List<LiveGrid.Cell> cells(LiveGrid.Row r){long from=LiveGrid.floor(now()),to=Math.max(start+LiveGrid.SPAN,time)+LiveGrid.Cache.BLOCK;return LiveGrid.cells(cache.range(r.id,from,to),from,to,cache.has(r.id,start,start+LiveGrid.SPAN));}
    LiveGrid.Cell cell(){LiveGrid.Row r=current();if(r==null)return null;List<LiveGrid.Cell> c=cells(r);int i=LiveGrid.at(c,Math.max(time,now()));return i<0?null:c.get(i);}
    /** New rows (filter or line-up change), keeping the focused channel when it is still listed. */
    void setRows(List<LiveGrid.Row> values,String keep){
        rows=values;int index=-1;for(int i=0;i<rows.size()&&keep!=null;i++)if(rows.get(i).is(keep)){index=i;break;}
        row=index<0?0:index;top=Math.max(0,Math.min(top,row));changed();
    }
    void jumpToNow(){time=now();start=LiveGrid.floor(time);changed();}
    void jumpTo(long t){time=Math.max(now(),t);start=LiveGrid.floor(time);changed();}
    boolean atNow(){LiveGrid.Cell c=cell();return c==null||c.airing(now())||c.start<=now();}
    void changed(){
        long now=now();time=Math.max(time,now);start=LiveGrid.window(start,time,now);
        if(!rows.isEmpty()){row=Math.max(0,Math.min(row,rows.size()-1));if(row<top)top=row;if(row>=top+visible())top=row-visible()+1;}
        invalidate();if(rows.isEmpty())return;
        LiveGrid.Row r=current();LiveGrid.Cell c=cell();listener.focus(r,c);
        setContentDescription(r.label()+(c==null?"":", "+c.title()+", "+clock.format(new Date(c.start*1000))+" to "+clock.format(new Date(c.end*1000))));
        if(hasFocus())sendAccessibilityEvent(AccessibilityEvent.TYPE_VIEW_SELECTED);
        listener.need(rows.subList(Math.max(0,top-15),Math.min(rows.size(),top+visible()+15)),start,start+LiveGrid.SPAN);
    }
    void move(int delta){if(rows.isEmpty())return;row=Math.max(0,Math.min(rows.size()-1,row+delta));changed();}
    static boolean confirm(int k){return k==KeyEvent.KEYCODE_DPAD_CENTER||k==KeyEvent.KEYCODE_ENTER||k==KeyEvent.KEYCODE_NUMPAD_ENTER;}
    @Override public boolean onKeyDown(int k,KeyEvent e){
        if(rows.isEmpty())return super.onKeyDown(k,e);
        long now=now();time=Math.max(time,now);int step=e.getRepeatCount()>8?3:1;
        switch(k){
            case KeyEvent.KEYCODE_DPAD_UP:if(row==0)return false;move(-step);return true;
            case KeyEvent.KEYCODE_DPAD_DOWN:move(step);return true;
            case KeyEvent.KEYCODE_DPAD_RIGHT:{List<LiveGrid.Cell> c=cells(current());int i=LiveGrid.at(c,time);if(i>=0&&i+1<c.size()&&c.get(i+1).start<now+LiveGrid.WEEK){time=LiveGrid.focusTime(c.get(i+1),now);changed();}return true;}
            // No catch-up: Left on the programme on air leaves the grid (to the sidebar).
            case KeyEvent.KEYCODE_DPAD_LEFT:{List<LiveGrid.Cell> c=cells(current());int i=LiveGrid.at(c,time);if(i<=0||c.get(i).start<=now)return false;time=LiveGrid.focusTime(c.get(i-1),now);changed();return true;}
            case KeyEvent.KEYCODE_CHANNEL_UP:case KeyEvent.KEYCODE_PAGE_UP:case KeyEvent.KEYCODE_MEDIA_REWIND:move(-visible());return true;
            case KeyEvent.KEYCODE_CHANNEL_DOWN:case KeyEvent.KEYCODE_PAGE_DOWN:case KeyEvent.KEYCODE_MEDIA_FAST_FORWARD:move(visible());return true;
            case KeyEvent.KEYCODE_MENU:listener.menu(current(),cell());return true;
            case KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE:case KeyEvent.KEYCODE_MEDIA_PLAY:if(e.getRepeatCount()==0)listener.select(current(),cell(),true);return true;
        }
        if(confirm(k)){e.startTracking();return true;}
        if(k>=KeyEvent.KEYCODE_0&&k<=KeyEvent.KEYCODE_9){if(e.getRepeatCount()==0)digit(k-KeyEvent.KEYCODE_0);return true;}
        return super.onKeyDown(k,e);
    }
    @Override public boolean onKeyLongPress(int k,KeyEvent e){if(confirm(k)&&!rows.isEmpty()){listener.menu(current(),cell());return true;}return super.onKeyLongPress(k,e);}
    @Override public boolean onKeyUp(int k,KeyEvent e){if(confirm(k)&&!rows.isEmpty()){if(e.isTracking()&&!e.isCanceled())listener.select(current(),cell(),false);return true;}return super.onKeyUp(k,e);}
    /** Channel number entry: jumps after 1.5 s, or at four digits. */
    void digit(int d){digits+=d;removeCallbacks(typed);if(digits.length()>=4)jump();else postDelayed(typed,1500);invalidate();}
    void jump(){removeCallbacks(typed);if(digits.isEmpty())return;int i=LiveGrid.number(rows,Integer.parseInt(digits));digits="";if(i>=0){row=i;top=Math.max(0,i-1);}changed();}
    @Override public boolean onTouchEvent(MotionEvent e){
        if(e.getAction()==MotionEvent.ACTION_UP&&!rows.isEmpty()&&e.getY()>ruler){
            row=Math.min(rows.size()-1,top+(int)((e.getY()-ruler)/rowHeight));
            if(e.getX()>column)time=start+(long)((e.getX()-column)*LiveGrid.SPAN/Math.max(1f,getWidth()-column));
            changed();requestFocus();performClick();return true;
        }
        return e.getAction()==MotionEvent.ACTION_DOWN||super.onTouchEvent(e);
    }
    @Override public boolean performClick(){super.performClick();if(!rows.isEmpty())listener.select(current(),cell(),false);return true;}
    @Override protected void onFocusChanged(boolean focused,int direction,Rect previous){super.onFocusChanged(focused,direction,previous);invalidate();if(focused)changed();}
    @Override protected void onSizeChanged(int w,int h,int oldW,int oldH){super.onSizeChanged(w,h,oldW,oldH);if(!rows.isEmpty())changed();}
    @Override protected void onDetachedFromWindow(){removeCallbacks(typed);super.onDetachedFromWindow();}
    Drawable logo(LiveGrid.Row r){
        if(r.logo.isEmpty())return null;Drawable d=logos.get(r.id);
        if(d==null&&requested.add(r.id)){String url=a.prefs.getString("proxyUrl","")+r.logo;
            Glide.with(a).load(new GlideUrl(url,new LazyHeaders.Builder().addHeader("Authorization","Bearer "+a.prefs.getString("proxyToken","")).build())).into(new CustomTarget<Drawable>(a.dp(96),a.dp(56)){
                @Override public void onResourceReady(Drawable resource,Transition<? super Drawable> transition){logos.put(r.id,resource);invalidate();}
                @Override public void onLoadCleared(Drawable placeholder){}
            });}
        return d;
    }
    String day(long t){Calendar c=Calendar.getInstance(),d=Calendar.getInstance();d.setTimeInMillis(t*1000);int diff=d.get(Calendar.DAY_OF_YEAR)-c.get(Calendar.DAY_OF_YEAR)+(d.get(Calendar.YEAR)-c.get(Calendar.YEAR))*365;return diff==0?"Today":diff==1?"Tomorrow":dayFormat.format(new Date(t*1000));}
    void text(Canvas c,String value,TextPaint paint,float x,float y,float width){if(width<a.dp(12))return;c.drawText(TextUtils.ellipsize(value,paint,width,TextUtils.TruncateAt.END).toString(),x,y,paint);}
    @Override protected void onDraw(Canvas c){
        long now=now();int w=getWidth(),h=getHeight();float x0=column,pps=(w-column)/(float)LiveGrid.SPAN;
        small.setColor(TvStyle.SECONDARY);
        text(c,day(start),small,a.dp(4),ruler-a.dp(9),column-a.dp(8));
        fill.setColor(TvStyle.BORDER);
        for(long t=start;t<start+LiveGrid.SPAN;t+=LiveGrid.SLOT){float x=x0+(t-start)*pps;c.drawRect(x,ruler-a.dp(7),x+a.dp(1),ruler-a.dp(2),fill);text(c,clock.format(t*1000),small,x+a.dp(6),ruler-a.dp(9),LiveGrid.SLOT*pps-a.dp(8));}
        if(rows.isEmpty()){small.setColor(TvStyle.SECONDARY);c.drawText("No channels in this view. Choose another category or show all channels.",x0,ruler+a.dp(30),small);return;}
        for(int i=top;i<Math.min(rows.size(),top+visible()+1);i++)drawRow(c,rows.get(i),i==row&&hasFocus(),ruler+(i-top)*rowHeight,now,x0,pps);
        if(now>=start&&now<start+LiveGrid.SPAN){
            float x=x0+(now-start)*pps;fill.setColor(TvStyle.ACCENT);c.drawRect(x-a.dp(1),ruler-a.dp(4),x+a.dp(1),h,fill);
            marker.reset();marker.moveTo(x-a.dp(5),ruler-a.dp(8));marker.lineTo(x+a.dp(5),ruler-a.dp(8));marker.lineTo(x,ruler-a.dp(2));marker.close();c.drawPath(marker,fill);
        }
        if(!digits.isEmpty()){title.setColor(TvStyle.TEXT);float tw=title.measureText(digits)+a.dp(28);rect.set(w-tw,ruler+a.dp(6),w-a.dp(4),ruler+a.dp(44));fill.setColor(TvStyle.SCRIM);c.drawRoundRect(rect,radius,radius,fill);c.drawText(digits,rect.left+a.dp(14),rect.bottom-a.dp(13),title);}
    }
    void drawRow(Canvas c,LiveGrid.Row r,boolean focusedRow,float y,long now,float x0,float pps){
        float top=y+gap,bottom=y+rowHeight-gap;
        rect.set(0,top,column-a.dp(4),bottom);fill.setColor(focusedRow?TvStyle.RAISED:TvStyle.SURFACE);c.drawRoundRect(rect,radius,radius,fill);
        if(r.id.equals(playing)||r.is(playing)){fill.setColor(TvStyle.ACCENT);c.drawRect(0,top+a.dp(10),a.dp(3),bottom-a.dp(10),fill);}
        small.setColor(TvStyle.SECONDARY);if(r.number>0)c.drawText(String.valueOf(r.number),a.dp(10),y+rowHeight/2f+a.dp(4),small);
        float nameX=a.dp(44);Drawable logo=logo(r);
        if(logo!=null&&logo.getIntrinsicWidth()>0&&logo.getIntrinsicHeight()>0){
            float box=a.dp(36),boxH=a.dp(24),scale=Math.min(box/logo.getIntrinsicWidth(),boxH/logo.getIntrinsicHeight());int lw=(int)(logo.getIntrinsicWidth()*scale),lh=(int)(logo.getIntrinsicHeight()*scale);
            int lx=(int)(nameX+(box-lw)/2),ly=(int)(y+(rowHeight-lh)/2f);logo.setBounds(lx,ly,lx+lw,ly+lh);logo.draw(c);nameX+=box+a.dp(8);
        }
        name.setColor(TvStyle.TEXT);text(c,r.name,name,nameX,y+rowHeight/2f+a.dp(4),column-nameX-a.dp(10));
        List<LiveGrid.Cell> cells=cells(r);int focus=focusedRow?LiveGrid.at(cells,Math.max(time,now)):-1;long end=start+LiveGrid.SPAN;
        for(int i=0;i<cells.size();i++){
            LiveGrid.Cell cell=cells.get(i);if(cell.end<=start)continue;if(cell.start>=end)break;
            float l=x0+(Math.max(cell.start,start)-start)*pps+gap,right=x0+(Math.min(cell.end,end)-start)*pps-gap;if(right-l<1)continue;
            boolean airing=cell.airing(now),focused=i==focus;
            rect.set(l,top,right,bottom);fill.setColor(focused?TvStyle.RAISED:cell.programme==null?TvStyle.PLACEHOLDER:airing?0xff26262a:TvStyle.SURFACE);c.drawRoundRect(rect,radius,radius,fill);
            if(airing&&cell.programme!=null&&now>=start){float p=Math.max(0f,Math.min(1f,(now-Math.max(cell.start,start))/(float)Math.max(1,Math.min(cell.end,end)-Math.max(cell.start,start))));fill.setColor(TvStyle.ACCENT);c.drawRect(l,bottom-a.dp(3),l+(right-l)*p,bottom,fill);}
            if(focused){rect.inset(a.dp(1.5f),a.dp(1.5f));c.drawRoundRect(rect,radius,radius,stroke);}
            float tx=l+a.dp(10),width=right-l-a.dp(18);if(right-l<a.dp(24))continue;
            boolean reminded=reminded(cell,r);
            if(reminded){fill.setColor(TvStyle.ACCENT);c.drawCircle(right-a.dp(9),top+a.dp(9),a.dp(3),fill);width-=a.dp(10);}
            if(cell.programme!=null&&cell.programme.optBoolean("new")){badge.setColor(TvStyle.ACCENT);float bw=badge.measureText("NEW");if(width>bw+a.dp(40)){c.drawText("NEW",right-a.dp(8)-bw-(reminded?a.dp(10):0),top+a.dp(14),badge);width-=bw+a.dp(6);}}
            title.setColor(cell.programme==null?TvStyle.SECONDARY:TvStyle.TEXT);text(c,(cell.start<start?"‹ ":"")+cell.title(),title,tx,top+a.dp(18),width);
            small.setColor(focused?TvStyle.META:TvStyle.SECONDARY);text(c,detail(cell),small,tx,top+a.dp(35),right-l-a.dp(18));
        }
    }
    boolean reminded(LiveGrid.Cell cell,LiveGrid.Row r){
        if(cell.programme==null||reminders.isEmpty())return false;if(reminders.contains(r.id+":"+cell.start))return true;
        for(String m:r.members)if(reminders.contains(m+":"+cell.start))return true;return false;
    }
    String detail(LiveGrid.Cell cell){if(cell.programme==null)return "";String episode=cell.programme.optString("episode");return clock.format(cell.start*1000)+" - "+clock.format(cell.end*1000)+(episode.isEmpty()?"":"  ·  "+episode);}
}
