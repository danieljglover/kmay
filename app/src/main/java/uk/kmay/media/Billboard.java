package uk.kmay.media;

import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.Rect;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.view.*;
import android.widget.*;
import androidx.recyclerview.widget.RecyclerView;
import com.bumptech.glide.Glide;
import com.bumptech.glide.load.DataSource;
import com.bumptech.glide.load.DecodeFormat;
import com.bumptech.glide.load.engine.GlideException;
import com.bumptech.glide.request.RequestListener;
import com.bumptech.glide.request.target.Target;
import org.json.JSONObject;
import java.util.*;

/** Netflix-style billboard on Home and Discover. It stays at the top while the rows scroll beneath it, and shows
 *  whichever poster has focus; after three seconds that title's trailer fades in over the artwork. With the
 *  billboard's own buttons (or nothing) focused it is the full-size hero with the featured title. */
final class Billboard {
    /** The body scroller of every browse page. With a billboard it owns the scrolling: the focused row sits right
     *  under the billboard, and ScrollView's own focus scrolling is switched off so the two never fight. */
    static final class RowScroller extends ScrollView {
        Billboard billboard;
        long aligned;
        RowScroller(Context context){super(context);}
        @Override protected int computeScrollDeltaToGetChildRectOnScreen(Rect rect){return billboard==null?super.computeScrollDeltaToGetChildRectOnScreen(rect):0;}
        @Override public boolean executeKeyEvent(KeyEvent e){
            if(billboard!=null&&e.getAction()==KeyEvent.ACTION_DOWN&&e.getKeyCode()==KeyEvent.KEYCODE_DPAD_UP&&billboard.upFromFirstRow(findFocus()))return true;
            return super.executeKeyEvent(e);
        }
        @Override protected void onLayout(boolean changed,int l,int t,int r,int b){super.onLayout(changed,l,t,r,b);if(billboard!=null)billboard.realign();}
    }
    /** Section title height (dp) of billboard rows: 20sp text with 10/6 padding. */
    static final int TITLE=42;
    final MainActivity a;
    final BrowserScreen b;
    final RowScroller rows;
    final LinearLayout stage,header,copy,actions;
    final FrameLayout frame,artBox;
    final View actionsScroll;
    final ImageView[] art=new ImageView[2];
    final TextView eyebrow,name,meta,summary;
    final int expandedHeight,compactHeight;
    JSONObject featured,actionsFor;
    String featuredEyebrow="",artUrl="";
    boolean expanded=true,showingFeatured=true;
    int front;
    ValueAnimator resize;
    Runnable artLoad;
    final ViewTreeObserver.OnGlobalFocusChangeListener listener=(old,now)->focusChanged(now);

    /** Expanded and compact heights (dp) on a screen of the given height: the expanded one keeps the classic hero
     *  with a peek of the first row, the compact one leaves room for one row of titleDp + railDp and a peek of the next. */
    static int[] heights(int screen,int titleDp,int railDp){
        int expanded=Math.min(340,screen-150);
        return new int[]{expanded,Math.max(168,Math.min(expanded-40,screen-titleDp-railDp-40))};
    }

    Billboard(MainActivity a,BrowserScreen b){
        this.a=a;this.b=b;rows=b.scroller;rows.billboard=this;
        android.util.DisplayMetrics metrics=a.getResources().getDisplayMetrics();
        int screen=Math.round(metrics.heightPixels/metrics.density),rail=b.railHeight(false,true);
        int[] sizes=heights(screen,TITLE,rail);expandedHeight=a.dp(sizes[0]);compactHeight=a.dp(sizes[1]);
        stage=a.column();stage.setBackgroundColor(MainActivity.BG);
        frame=new FrameLayout(a);frame.setBackgroundColor(MainActivity.BG);
        artBox=new FrameLayout(a);frame.addView(artBox,new FrameLayout.LayoutParams(-1,expandedHeight,Gravity.TOP));
        for(int i=0;i<2;i++){art[i]=new ImageView(a);art[i].setScaleType(ImageView.ScaleType.CENTER_CROP);art[i].setAlpha(0f);artBox.addView(art[i],new FrameLayout.LayoutParams(-1,-1));}
        int bg=MainActivity.BG;
        View shade=new View(a);shade.setBackground(new GradientDrawable(GradientDrawable.Orientation.LEFT_RIGHT,new int[]{bg,TvStyle.alpha(bg,.92f),TvStyle.alpha(bg,.45f),TvStyle.alpha(bg,0)}));frame.addView(shade,new FrameLayout.LayoutParams(-1,-1));
        View top=new View(a);top.setBackground(new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM,new int[]{TvStyle.alpha(bg,.7f),TvStyle.alpha(bg,0)}));frame.addView(top,new FrameLayout.LayoutParams(-1,a.dp(70),Gravity.TOP));
        View fade=new View(a);fade.setBackground(new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM,new int[]{TvStyle.alpha(bg,0),bg}));frame.addView(fade,new FrameLayout.LayoutParams(-1,a.dp(110),Gravity.BOTTOM));
        header=a.row();header.setPadding(a.dp(32),a.dp(20),a.dp(30),0);
        boolean discover=a.page.equals("discover");
        TextView heading=a.text(discover?"Discover":"Home",21,MainActivity.INK);heading.setTypeface(Typeface.create("sans-serif",Typeface.BOLD));header.addView(heading,new LinearLayout.LayoutParams(0,-2,1));
        header.addView(a.text(discover?"Trending in the UK":"Katie's space",12,MainActivity.MUTED));frame.addView(header,new FrameLayout.LayoutParams(-1,-2,Gravity.TOP));
        copy=a.column();copy.setPadding(a.dp(32),0,a.dp(10),a.dp(18));
        frame.addView(copy,new FrameLayout.LayoutParams(copyWidth(metrics.widthPixels-a.dp(a.prefs.getBoolean("sidebarCompact",false)?76:168)),-2,Gravity.BOTTOM|Gravity.START));
        eyebrow=b.eyebrow("");copy.addView(eyebrow);
        name=a.text("",44,MainActivity.INK);name.setTypeface(Typeface.create("sans-serif-condensed",Typeface.BOLD));name.setLetterSpacing(-.01f);name.setEllipsize(android.text.TextUtils.TruncateAt.END);copy.addView(name);
        meta=a.text("",12,TvStyle.META);meta.setPadding(0,a.dp(8),0,a.dp(10));meta.setMaxLines(1);meta.setEllipsize(android.text.TextUtils.TruncateAt.END);copy.addView(meta);
        summary=a.text("",13,MainActivity.MUTED);summary.setMaxLines(2);summary.setEllipsize(android.text.TextUtils.TruncateAt.END);summary.setLineSpacing(a.dp(3),1);copy.addView(summary,new LinearLayout.LayoutParams(-1,-2));
        actions=b.controls(copy);actions.setPadding(0,a.dp(13),0,0);actionsScroll=(View)actions.getParent();
        // The copy follows the frame's width, which changes with the sidebar toggle.
        frame.addOnLayoutChangeListener((v,l,t,r,bottom,ol,ot,or,ob)->{if(r-l!=or-ol)frame.post(()->{ViewGroup.LayoutParams lp=copy.getLayoutParams();int width=copyWidth(frame.getWidth());if(lp.width!=width){lp.width=width;copy.setLayoutParams(lp);}});});
        // The shell's scroller moves under the billboard; the body's top padding goes, since rows align to the top.
        a.root.removeView(rows);
        stage.addView(frame,new LinearLayout.LayoutParams(-1,expandedHeight));
        stage.addView(rows,new LinearLayout.LayoutParams(-1,0,1));
        stage.addOnAttachStateChangeListener(new View.OnAttachStateChangeListener(){
            public void onViewAttachedToWindow(View v){v.getViewTreeObserver().addOnGlobalFocusChangeListener(listener);}
            public void onViewDetachedFromWindow(View v){v.getViewTreeObserver().removeOnGlobalFocusChangeListener(listener);if(artLoad!=null)a.handler.removeCallbacks(artLoad);}
        });
        a.root.addView(stage,new LinearLayout.LayoutParams(0,-1,1));
        int rowSpace=metrics.heightPixels-compactHeight-a.dp(TITLE+rail);
        a.body.setPadding(a.dp(26),0,a.dp(30),Math.max(a.dp(36),rowSpace));
    }
    int copyWidth(int frameWidth){return Math.min(a.dp(460),Math.max(a.dp(290),(int)(frameWidth*.55f)));}
    boolean active(){return stage.isAttachedToWindow();}

    /** The title shown when no poster has focus. A placeholder (charts still loading) has no buttons. */
    void featured(JSONObject item,String eyebrowText){
        featured=item;featuredEyebrow=eyebrowText;
        if(showingFeatured)showFeatured();
    }
    boolean actionsFocused(){return actionsScroll.hasFocus();}
    boolean placeholder(){return featured==null||featured.optBoolean("_placeholder");}
    void showFeatured(){
        if(featured==null)return;
        showingFeatured=true;bind(featured,featuredEyebrow,expanded);
        boolean buttons=expanded&&!placeholder();
        if(buttons&&actionsFor!=featured)buttons(featured);
        actionsScroll.setVisibility(buttons?View.VISIBLE:View.GONE);
    }
    void buttons(JSONObject item){
        actions.removeAllViews();actionsFor=item;
        Button play=a.button(b.store.resume(item)!=null?"Resume":"Play",()->b.playFeatured(item));a.style.button(play,true);play.setCompoundDrawables(a.style.icon("Play",MainActivity.INK),null,null,null);play.setCompoundDrawablePadding(a.dp(10));actions.addView(play);
        Button view=a.button("View details",()->b.open(item));a.style.overlay(view);actions.addView(view);
        Button save=a.button(a.isSaved(item)?"Saved":"+ My list",()->{});save.setOnClickListener(v->{a.toggleSaved(item);save.setText(a.isSaved(item)?"Saved":"+ My list");});a.style.overlay(save);actions.addView(save);
    }
    void bind(JSONObject item,String eyebrowText,boolean big){
        eyebrow.setText(eyebrowText);
        String title=item.optString("name","Untitled");name.setText(title);name.setTextSize(big?(title.length()>28?36:44):30);name.setMaxLines(big?2:1);
        meta.setText(meta(item));
        summary.setText(item.optString("description",big?"Your next story is one play away.":""));
        artwork(item);
    }
    /** Year, runtime and rating, plus what the poster's own caption said (watched, the episode to resume). */
    String meta(JSONObject item){
        List<String> parts=new ArrayList<>();String basics=b.metadata(item);if(!basics.isEmpty())parts.add(basics);
        // Continue watching remembers the episode; for a film the label is just its name.
        String label=item.optString("_videoLabel").trim().replaceAll("\\s+"," ");
        if(!label.isEmpty()&&!label.equals(item.optString("name")))parts.add(label);
        if(b.store.watched(item.optString("id")))parts.add("✓ Watched");
        return String.join("   ·   ",parts);
    }
    /** Artwork swaps with a short crossfade between two image views, a moment after the text, so a fast scroll
     *  through a row doesn't load every backdrop. */
    void artwork(JSONObject item){
        String url=item.optString("background","");if(url.isEmpty())url=item.optString("poster","");
        if(url.equals(artUrl))return;
        boolean first=artUrl.isEmpty();artUrl=url;
        if(artLoad!=null)a.handler.removeCallbacks(artLoad);
        if(url.isEmpty()){for(ImageView v:art)v.animate().alpha(0).setDuration(150).start();return;}
        String want=url;
        artLoad=()->{
            ImageView next=art[1-front];
            Glide.with(a).load(want).format(DecodeFormat.PREFER_RGB_565).dontAnimate().listener(new RequestListener<Drawable>(){
                // No artwork for this title: show the plain background rather than the previous title's picture.
                @Override public boolean onLoadFailed(GlideException e,Object model,Target<Drawable> target,boolean isFirst){next.post(()->{if(want.equals(artUrl))for(ImageView v:art)v.animate().alpha(0).setDuration(150).start();});return false;}
                @Override public boolean onResourceReady(Drawable resource,Object model,Target<Drawable> target,DataSource source,boolean isFirst){
                    next.post(()->{if(!want.equals(artUrl)||art[front]==next)return;ImageView old=art[front];front=1-front;next.animate().alpha(1).setDuration(150).start();old.animate().alpha(0).setDuration(150).start();});
                    return false;
                }
            }).into(next);
        };
        a.handler.postDelayed(artLoad,first?0:100);
    }

    void focusChanged(View now){
        if(now==null||!active())return;
        if(within(now,frame)){expand();return;}
        if(within(now,rows)){
            RecyclerView rail=now.getParent() instanceof RecyclerView&&b.rails.contains(now.getParent())?(RecyclerView)now.getParent():null;
            if(rail!=null&&rail.getAdapter() instanceof BrowserScreen.Posters){
                BrowserScreen.Posters posters=(BrowserScreen.Posters)rail.getAdapter();
                // After notifyDataSetChanged (Back from details) only the layout position is known until the next layout.
                int position=rail.getChildAdapterPosition(now);if(position==RecyclerView.NO_POSITION)position=rail.getChildLayoutPosition(now);
                if(position<0||position>=posters.items.size()){now.post(()->{if(now.hasFocus())focusChanged(now);});return;}
                JSONObject item=posters.items.get(position);
                showingFeatured=false;
                bind(item,(posters.ranked?"NO. "+(position+1)+" IN THE UK TODAY  ·  ":"")+(item.optString("type").equals("series")?"SERIES":"FILM"),false);
                compact();align(now);a.trailer.attach(artBox,2,item);
                return;
            }
            // Customize Home, Retry and the like: the featured title, without its trailer.
            compact();showFeatured();align(now);a.trailer.stop();
            return;
        }
        // The sidebar: the featured title at the current size; trailers wait until the rows or buttons have focus.
        showFeatured();a.trailer.stop();
    }
    void expand(){
        if(!expanded){expanded=true;header.setVisibility(View.VISIBLE);header.setAlpha(0);header.animate().alpha(1).setDuration(200).start();resize(expandedHeight);}
        showFeatured();rows.smoothScrollTo(0,0);
        if(placeholder())a.trailer.stop();else a.trailer.attach(artBox,2,featured);
    }
    void compact(){
        if(!expanded)return;
        expanded=false;header.setVisibility(View.GONE);actionsScroll.setVisibility(View.GONE);resize(compactHeight);
    }
    void resize(int target){
        if(resize!=null)resize.cancel();
        LinearLayout.LayoutParams lp=(LinearLayout.LayoutParams)frame.getLayoutParams();
        resize=ValueAnimator.ofInt(lp.height,target);resize.setDuration(200);
        resize.addUpdateListener(v->{lp.height=(int)v.getAnimatedValue();frame.setLayoutParams(lp);artBox.setTranslationY(-(expandedHeight-lp.height)*.35f);});
        resize.start();
    }
    /** Up from the first row: back to the billboard's buttons (swallowed while the featured title is a placeholder). */
    boolean upFromFirstRow(View focused){
        View section=section(focused);if(section==null)return false;
        for(int i=0;i<a.body.getChildCount();i++){View child=a.body.getChildAt(i);if(child==section)break;if(child.hasFocusable())return false;}
        toTop();return true;
    }
    /** Back while browsing rows returns to the top, as on Netflix; false when already there. */
    boolean backToTop(){
        if(!active()||expanded||placeholder())return false;
        toTop();return true;
    }
    void toTop(){
        if(placeholder())return;
        expanded=true;header.setVisibility(View.VISIBLE);header.setAlpha(1);showFeatured();resize(expandedHeight);rows.smoothScrollTo(0,0);
        View play=actions.getChildAt(0);if(play!=null)play.requestFocus();
    }
    /** Keep the focused row at the top when rows above it finish loading and change height. */
    void realign(){
        if(expanded||System.currentTimeMillis()-rows.aligned<400)return;
        View focused=rows.findFocus();View section=focused==null?null:section(focused);
        if(section!=null&&section.getTop()!=rows.getScrollY())rows.scrollTo(0,section.getTop());
    }
    void align(View view){View section=section(view);if(section==null)return;rows.aligned=System.currentTimeMillis();rows.smoothScrollTo(0,section.getTop());}
    /** The direct child of the body that holds this view: a row's section, or Customize Home. */
    View section(View view){
        View v=view;
        while(v!=null&&v.getParent()!=a.body)v=v.getParent() instanceof View?(View)v.getParent():null;
        return v;
    }
    static boolean within(View view,View ancestor){
        for(View v=view;v!=null;v=v.getParent() instanceof View?(View)v.getParent():null)if(v==ancestor)return true;
        return false;
    }
    /** After Back from details, or returning to the app: the focused poster's trailer carries on or restarts. */
    void refocus(View focus){if(focus!=null)focusChanged(focus);}
}
