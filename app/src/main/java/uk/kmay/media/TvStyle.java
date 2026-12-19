package uk.kmay.media;

import android.content.res.ColorStateList;
import android.graphics.*;
import android.graphics.drawable.*;
import android.view.*;
import android.widget.*;

/** Shared TV design primitives: black surfaces, one red accent and a white focus ring.
 *  Focus is shown with drawable states and state animators only, because screens such as
 *  LiveScreen install their own focus listeners. Icons use one stroke weight and stay sharp at every density. */
final class TvStyle {
    static final int BACKGROUND=0xff0b0b0c, SURFACE=0xff1d1d1f, RAISED=0xff313134, TEXT=0xffffffff,
        SECONDARY=0xffb3b3b3, ACCENT=0xfff22233, ACCENT_FOCUS=0xffff3d4b, ACCENT_DEEP=0xffb8121e, BORDER=0xff2c2c2f,
        RING=0xffffffff, PLACEHOLDER=0xff1a1a1c, META=0xffdadada, SCRIM=0xe6000000, DISABLED=0xff141415;
    static final int RADIUS=6, RING_WIDTH=3;
    final MainActivity a;
    TvStyle(MainActivity a){this.a=a;}
    static int alpha(int color,float alpha){return Math.round(alpha*255)<<24|color&0xffffff;}
    GradientDrawable surface(int color,int stroke,int radius){return surface(color,stroke,radius,1);}
    GradientDrawable surface(int color,int stroke,int radius,int width){
        GradientDrawable d=new GradientDrawable();d.setColor(color);d.setCornerRadius(a.dp(radius));
        if(stroke!=0)d.setStroke(a.dp(width),stroke);return d;
    }
    /** Resting look plus the shared disabled, focused (white ring, lifted fill) and pressed states. */
    StateListDrawable states(Drawable resting,int focusFill,int pressFill){
        StateListDrawable d=new StateListDrawable();
        d.addState(new int[]{-android.R.attr.state_enabled},surface(DISABLED,0,RADIUS));
        d.addState(new int[]{android.R.attr.state_focused},surface(focusFill,RING,RADIUS,RING_WIDTH));
        d.addState(new int[]{android.R.attr.state_pressed},surface(pressFill,RING,RADIUS,RING_WIDTH));
        d.addState(new int[]{},resting);return d;
    }
    StateListDrawable background(int resting,boolean primary){
        return primary?states(surface(resting,0,RADIUS),ACCENT_FOCUS,ACCENT_DEEP):states(surface(resting,resting==0?0:BORDER,RADIUS),RAISED,RAISED);
    }
    void button(Button b,boolean primary){
        b.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));b.setTextSize(13);b.setLetterSpacing(.015f);b.setStateListAnimator(null);
        b.setTextColor(new ColorStateList(new int[][]{new int[]{-android.R.attr.state_enabled},new int[]{}},new int[]{SECONDARY,TEXT}));
        b.setBackground(background(primary?ACCENT:SURFACE,primary));b.setPadding(a.dp(18),0,a.dp(18),0);b.setMinHeight(a.dp(42));b.setMinimumHeight(a.dp(42));
    }
    void secondary(Button b){b.setBackground(background(0,false));}
    /** Translucent action over artwork, like the "More info" buttons on streaming heroes. */
    void overlay(Button b){b.setBackground(states(surface(0x33ffffff,0,RADIUS),0x59ffffff,0x59ffffff));}
    /** Sidebar item: the active page gets a red bar on its leading edge. */
    StateListDrawable navBackground(boolean active){
        LayerDrawable rest=new LayerDrawable(new Drawable[]{surface(active?ACCENT:0,0,2)});
        rest.setLayerGravity(0,Gravity.START|Gravity.FILL_VERTICAL);rest.setLayerWidth(0,a.dp(3));rest.setLayerInsetTop(0,a.dp(11));rest.setLayerInsetBottom(0,a.dp(11));
        return states(rest,RAISED,RAISED);
    }
    /** Thin progress meter on a 0-1000 scale: a rounded dark track with a red fill. */
    void meter(ProgressBar bar){
        LayerDrawable d=new LayerDrawable(new Drawable[]{surface(BORDER,0,RADIUS),new ClipDrawable(surface(ACCENT,0,RADIUS),Gravity.START,ClipDrawable.HORIZONTAL)});
        d.setId(0,android.R.id.background);d.setId(1,android.R.id.progress);bar.setProgressDrawable(d);bar.setMax(1000);
    }
    void label(TextView label){label.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));label.setLetterSpacing(.16f);label.setTextSize(10);label.setTextColor(SECONDARY);}
    Drawable icon(String name,int color){Glyph icon=new Glyph(name,color);icon.setBounds(0,0,a.dp(20),a.dp(20));return icon;}
    /** Icon that brightens when its view is focused. */
    Drawable icon(String name,int resting,int focused){
        StateListDrawable d=new StateListDrawable();d.addState(new int[]{android.R.attr.state_focused},new Glyph(name,focused));d.addState(new int[]{},new Glyph(name,resting));
        d.setBounds(0,0,a.dp(20),a.dp(20));return d;
    }
    static ColorStateList focusText(int resting){return new ColorStateList(new int[][]{new int[]{android.R.attr.state_focused},new int[]{}},new int[]{TEXT,resting});}
    /** Poster tile: artwork with rounded corners that zooms and gains a white frame when the tile is focused. */
    void poster(View card,ImageView image,TextView title){
        card.setBackground(null);if(android.os.Build.VERSION.SDK_INT>=26)card.setDefaultFocusHighlightEnabled(false);
        image.setBackground(surface(PLACEHOLDER,0,RADIUS));image.setClipToOutline(true);followParent(image);
        StateListDrawable frame=new StateListDrawable();frame.addState(new int[]{android.R.attr.state_focused},surface(0,RING,RADIUS,RING_WIDTH));image.setForeground(frame);
        followParent(title);title.setTextColor(focusText(SECONDARY));
        android.animation.StateListAnimator zoom=new android.animation.StateListAnimator();
        zoom.addState(new int[]{android.R.attr.state_focused},lift(card,1.08f,a.dp(8)));zoom.addState(new int[]{},lift(card,1f,0));
        card.setStateListAnimator(zoom);
    }
    /** Lets a child show its parent's focus. A ViewGroup only forwards state to such children when they are
     *  added, so a child that is already attached is re-added in place. */
    static void followParent(View child){
        child.setDuplicateParentStateEnabled(true);
        if(child.getParent() instanceof ViewGroup){ViewGroup parent=(ViewGroup)child.getParent();int index=parent.indexOfChild(child);ViewGroup.LayoutParams lp=child.getLayoutParams();parent.removeViewAt(index);parent.addView(child,index,lp);}
    }
    static android.animation.Animator lift(View v,float scale,float z){
        android.animation.AnimatorSet set=new android.animation.AnimatorSet();
        set.playTogether(android.animation.ObjectAnimator.ofFloat(v,View.SCALE_X,scale),android.animation.ObjectAnimator.ofFloat(v,View.SCALE_Y,scale),android.animation.ObjectAnimator.ofFloat(v,View.TRANSLATION_Z,z));
        set.setDuration(150);return set;
    }
    static final class Glyph extends Drawable {
        final String name;final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);
        Glyph(String name,int color){this.name=name;p.setColor(color);p.setStyle(Paint.Style.STROKE);p.setStrokeWidth(1.6f);p.setStrokeCap(Paint.Cap.ROUND);p.setStrokeJoin(Paint.Join.ROUND);}
        public void draw(Canvas c){int save=c.save();Rect b=getBounds();c.translate(b.left,b.top);c.scale(b.width()/24f,b.height()/24f);
            switch(name){
                case "Home":path(c,3,11,12,3,21,11);path(c,5,10,5,21,10,21,10,15,14,15,14,21,19,21,19,10);break;
                case "Discover":c.drawCircle(12,12,9,p);path(c,16,8,13.6f,13.6f,8,16,10.4f,10.4f,16,8);break;
                case "Films":c.drawRoundRect(3,5,21,20,2,2,p);c.drawLine(3,10,21,10,p);c.drawLine(8,5,6,10,p);c.drawLine(14,5,12,10,p);c.drawLine(20,5,18,10,p);break;
                case "Live TV":
                case "Series":c.drawRoundRect(3,5,21,18,2,2,p);c.drawLine(8,22,16,22,p);c.drawLine(12,18,12,22,p);break;
                case "My list":path(c,6,3,18,3,18,22,12,18,6,22,6,3);break;
                case "Search":c.drawCircle(10,10,6.5f,p);c.drawLine(15,15,21,21,p);break;
                case "Settings":c.drawLine(3,6,21,6,p);c.drawLine(3,12,21,12,p);c.drawLine(3,18,21,18,p);c.drawCircle(8,6,2,p);c.drawCircle(16,12,2,p);c.drawCircle(10,18,2,p);break;
                case "Collapse":path(c,14,5,7,12,14,19);break;
                case "Expand":path(c,9,5,16,12,9,19);break;
                case "Play":p.setStyle(Paint.Style.FILL);path(c,7,4,20,12,7,20,7,4);p.setStyle(Paint.Style.STROKE);break;
                case "Check":path(c,5,12.5f,10,17.5f,19,7);break;
                case "Cross":c.drawLine(7,7,17,17,p);c.drawLine(17,7,7,17,p);break;
                case "Clock":c.drawCircle(12,12,9,p);path(c,12,7,12,12,15.5f,14);break;
                default:c.drawRoundRect(4,4,20,20,2,2,p);c.drawLine(4,12,20,12,p);c.drawLine(12,4,12,20,p);
            }c.restoreToCount(save);
        }
        void path(Canvas c,float... xy){Path path=new Path();path.moveTo(xy[0],xy[1]);for(int i=2;i<xy.length;i+=2)path.lineTo(xy[i],xy[i+1]);c.drawPath(path,p);}
        public void setAlpha(int alpha){p.setAlpha(alpha);invalidateSelf();}
        public void setColorFilter(ColorFilter filter){p.setColorFilter(filter);invalidateSelf();}
        public int getOpacity(){return PixelFormat.TRANSLUCENT;}
    }
}
