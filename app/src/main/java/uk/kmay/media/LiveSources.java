package uk.kmay.media;

import android.app.AlertDialog;
import android.view.Gravity;
import android.widget.*;
import org.json.*;
import java.util.*;

/** Live source management and country packs, both kept on the proxy. */
final class LiveSources {
    private LiveSources(){}
    static void show(LiveScreen live){
        MainActivity a=live.a;live.cancel();a.shell("liveSources");a.heading("Live sources","Playlists, programme guides and sports providers");
        TextView status=a.text("Loading source status…",13,MainActivity.MUTED);a.body.addView(status);
        LinearLayout controls=a.browser.controls(a.body);controls.addView(a.button("Add playlist",()->edit(live,null,"m3u")));controls.addView(a.button("Add guide",()->edit(live,null,"xmltv")));
        controls.addView(a.button("Countries",()->countries(live)));
        controls.addView(a.button("Refresh now",()->live.call("/v1/live/refresh",new JSONObject(),v->{a.toast("Refresh requested. Check status shortly.");show(live);},m->status.setText(m))));controls.addView(a.button("Retry",()->show(live)));controls.addView(a.button("Back to Live TV",live::show));
        live.call("/v1/live/sources",null,value->{status.setText(value.optBoolean("refreshing")?"Refreshing. Previous data remains available.":"Select a source to manage it. Guide feeds do not provide video.");
            for(JSONObject source:Net.objects(value.optJSONArray("sources"))){JSONObject playback=source.optJSONObject("playback");String label=(source.optBoolean("enabled")?"● ":"○ ")+source.optString("name")+"\n"+source.optString("kind")+" / "+(playback==null?"":playback.optString("status"))+" · ID: "+source.optString("id")+" · "+(source.optLong("updated")==0?"Not yet refreshed":live.clock(source.optLong("updated")))+(source.optString("error").isEmpty()?"":"\n"+source.optString("error"));
                Button b=a.button(label,()->menu(live,source));b.setMaxLines(3);b.setGravity(Gravity.START|Gravity.CENTER_VERTICAL);a.body.addView(b,new LinearLayout.LayoutParams(-1,a.dp(82)));}
            List<JSONObject> candidates=Net.objects(value.optJSONArray("candidates"));if(!candidates.isEmpty()){a.body.addView(a.sectionTitle("Discovered websites"));for(JSONObject c:candidates)a.body.addView(a.text(c.optString("name")+" · "+c.optString("host")+" · "+c.optString("status"),12,MainActivity.MUTED));}
        },m->status.setText(m+"  Use Retry to try again."));
    }
    static void menu(LiveScreen live,JSONObject source){List<String> choices=new ArrayList<>(Arrays.asList(source.optBoolean("enabled")?"Disable":"Enable","Remove"));if(Arrays.asList("m3u","xmltv").contains(source.optString("kind")))choices.add("Replace URL / rename");
        live.choose(source.optString("name"),choices,v->{if(v.startsWith("Replace")){edit(live,source,source.optString("kind"));return;}Runnable action=()->live.call("/v1/live/sources/"+source.optString("id")+"/"+v.toLowerCase(Locale.ROOT),new JSONObject(),r->show(live),live.a::toast);
            if(v.equals("Remove"))new AlertDialog.Builder(live.a).setTitle("Remove "+source.optString("name")+"?").setPositiveButton("Remove",(d,w)->action.run()).setNegativeButton("Cancel",null).show();else action.run();});}
    static void edit(LiveScreen live,JSONObject old,String kind){MainActivity a=live.a;EditText name=new EditText(a);name.setHint("Source name");if(old!=null)name.setText(old.optString("name"));EditText url=new EditText(a);url.setHint("https://… "+(kind.equals("m3u")?"playlist.m3u":"guide.xml.gz"));url.setSingleLine();
        new AlertDialog.Builder(a).setTitle("Add / replace "+kind).setMessage("Full source URLs stay on your proxy. To edit, enter the replacement URL.").setView(a.dialogForm(name,url)).setPositiveButton("Save",(d,w)->{JSONObject data=live.json("name",name.getText().toString().trim(),"kind",kind,"url",url.getText().toString().trim());try{if(old!=null)data.put("id",old.optString("id"));}catch(Exception ignored){}live.call("/v1/live/sources",data,v->live.call("/v1/live/refresh",new JSONObject(),r->show(live),a::toast),a::toast);}).setNegativeButton("Cancel",null).show();}

    /** Country picker: switch the guide to another country, or add/remove a country pack on the proxy. */
    static void countries(LiveScreen live){
        MainActivity a=live.a;
        live.call("/v1/live/countries",null,value->{
            List<JSONObject> all=Net.objects(value.optJSONArray("countries"));String current=live.country.isEmpty()?"uk":live.country;
            all.sort(Comparator.comparing((JSONObject c)->!c.optString("code").equals(current)).thenComparing(c->!c.optBoolean("enabled")).thenComparing(c->c.optString("name")));
            String[] labels=new String[all.size()];
            for(int i=0;i<labels.length;i++){JSONObject c=all.get(i);boolean on=c.optBoolean("enabled");
                labels[i]=(c.optString("code").equals(current)?"✓ ":"")+c.optString("name")+"  ·  "+(on?c.optBoolean("refreshing")?"Importing channels…":c.optInt("rows")+" channels":"Add country");}
            new AlertDialog.Builder(a).setTitle("Country").setItems(labels,(d,i)->{JSONObject c=all.get(i);String code=c.optString("code");
                if(!c.optBoolean("enabled")){add(live,c);return;}
                if(!c.optBoolean("pack")||code.equals("uk")){if(!code.equals(current))open(live,code);return;}
                List<String> choices=new ArrayList<>();if(!code.equals(current))choices.add("Show "+c.optString("name"));choices.add("Refresh this country");if(c.optBoolean("pack"))choices.add("Remove "+c.optString("name"));
                live.choose(c.optString("name"),choices,v->{if(v.startsWith("Show"))open(live,code);if(v.startsWith("Refresh"))live.call("/v1/live/countries/"+code+"/enable",new JSONObject(),r->a.toast("Refreshing "+c.optString("name")+"."),a::toast);
                    if(v.startsWith("Remove"))new AlertDialog.Builder(a).setTitle("Remove "+c.optString("name")+"?").setMessage("Its channels leave the guide. Channel numbers are kept if you add it again.").setPositiveButton("Remove",(x,y)->live.call("/v1/live/countries/"+code+"/disable",new JSONObject(),r->open(live,"uk"),a::toast)).setNegativeButton("Cancel",null).show();});
            }).setNegativeButton("Close",null).show();
        },a::toast);
    }
    static void add(LiveScreen live,JSONObject c){MainActivity a=live.a;String name=c.optString("name");
        new AlertDialog.Builder(a).setTitle("Add "+name+"?").setMessage("Your proxy will import "+name+"'s free channels and programme guides. This takes a few minutes. Some streams from other countries may not play here.")
            .setPositiveButton("Add",(d,w)->live.call("/v1/live/countries/"+c.optString("code")+"/enable",new JSONObject(),r->{a.toast("Adding "+name+". Its channels appear when the import finishes.");open(live,c.optString("code"));},a::toast)).setNegativeButton("Cancel",null).show();}
    static void open(LiveScreen live,String code){live.country=code;live.etag="";live.rows=new ArrayList<>();live.focused="";live.a.prefs.edit().putString("live:country",code).apply();live.show();}
}
