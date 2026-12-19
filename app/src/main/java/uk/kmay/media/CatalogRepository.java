package uk.kmay.media;

import org.json.*;
import java.util.*;

/** Read provider capabilities from manifests before displaying catalogue controls. */
final class CatalogRepository {
    static final class Catalog {
        final String key, name, base, type, id;
        final boolean search, skip;
        Catalog(String base, String type, String id, String name, boolean search, boolean skip) {
            this.base=base; this.type=type; this.id=id; this.name=name; this.search=search; this.skip=skip;
            key=base+"|"+type+"|"+id;
        }
        String url(String query, String genre, int offset) {
            List<String> extras=new ArrayList<>();
            if (!query.isEmpty() && search) extras.add("search="+Net.segment(query));
            if (!genre.isEmpty() && base.equals(Net.CATALOG)) extras.add("genre="+Net.segment(genre));
            if (offset>0 && skip) extras.add("skip="+offset);
            return base+"/catalog/"+Net.segment(type)+"/"+Net.segment(id)+(extras.isEmpty()?"":"/"+String.join("&",extras))+".json";
        }
    }
    static Catalog films() { return new Catalog(Net.CATALOG,"movie","top","Films",true,true); }
    static Catalog series() { return new Catalog(Net.CATALOG,"series","top","Series",true,true); }

    /** Discovery lists from the "Streaming Catalogs" Stremio add-on, set up for the UK. The add-on keeps them current.
     *  The path segment is base64 of "nfx,bbc,dnp,amp,itv,atp,al4::GB:0:0:1:GB": services, RPDB key (none), country,
     *  timestamp, Netflix global Top 10 (off), Netflix country Top 10 (on) and its country. */
    static final String TRENDING="https://7a82163c306e-stremio-netflix-catalog-addon.baby-beamup.club/bmZ4LGJiYyxkbnAsYW1wLGl0dixhdHAsYWw0OjpHQjowOjA6MTpHQg==";
    static final String[][] SERVICES={{"nfx","Netflix"},{"bbc","BBC iPlayer"},{"dnp","Disney+"},{"amp","Prime Video"},{"itv","ITVX"},{"atp","Apple TV+"},{"al4","Channel 4"}};
    /** Netflix's UK Top 10, for "series" or "movie". */
    static Catalog topTen(String type) { return new Catalog(TRENDING,type,"netflix-top10-GB",type.equals("movie")?"Top 10 films":"Top 10 shows",false,false); }
    static Catalog trending(String service,String type,String name) { return new Catalog(TRENDING,type,service,name,false,false); }
    /** Takes from each list in turn (shows and films alike), skipping repeats and lists that failed to load. */
    static List<JSONObject> interleave(List<List<JSONObject>> lists,int limit) {
        List<JSONObject> out=new ArrayList<>();Set<String> seen=new HashSet<>();
        for(int i=0;out.size()<limit;i++) {
            boolean more=false;
            for(List<JSONObject> list:lists) {
                if(list==null||i>=list.size())continue;more=true;
                JSONObject item=list.get(i);if(seen.add(item.optString("type")+":"+item.optString("id"))&&out.size()<limit)out.add(item);
            }
            if(!more)break;
        }
        return out;
    }
    static List<Catalog> addons(LibraryStore store) {
        List<Catalog> out=new ArrayList<>();
        for(JSONObject addon:Net.objects(store.array("addons"))) {
            JSONObject manifest=addon.optJSONObject("manifest"); if(manifest==null)continue;
            for(JSONObject cat:Net.objects(manifest.optJSONArray("catalogs"))) {
                boolean search=false,skip=false,required=false;
                for(JSONObject extra:Net.objects(cat.optJSONArray("extra"))) {
                    String name=extra.optString("name"); if(name.equals("search"))search=true; else if(name.equals("skip"))skip=true;
                    if(extra.optBoolean("isRequired"))required=true;
                }
                if(!required)out.add(new Catalog(addon.optString("base"),cat.optString("type"),cat.optString("id"),cat.optString("name",manifest.optString("name")),search,skip));
            }
        }
        return out;
    }
    static List<JSONObject> load(Catalog cat,String query,String genre,int offset)throws Exception {
        List<JSONObject> items=Net.objects(Net.json(cat.url(query,genre,offset)).optJSONArray("metas"));
        for(JSONObject item:items) { item.put("_base",cat.base); if(!item.has("type"))item.put("type",cat.type); }
        return items;
    }
    static JSONObject details(JSONObject item)throws Exception {
        JSONObject full=Net.json(item.optString("_base",Net.CATALOG)+"/meta/"+Net.segment(item.optString("type","movie"))+"/"+Net.segment(item.optString("id"))+".json").getJSONObject("meta");
        full.put("_base",item.optString("_base",Net.CATALOG)); if(!full.has("type"))full.put("type",item.optString("type","movie"));
        return full;
    }
}
