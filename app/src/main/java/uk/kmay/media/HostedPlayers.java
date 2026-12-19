package uk.kmay.media;

import java.util.*;

/** Hosted players for standalone mode. Keep in step with the proxy's HOSTED adapters. */
final class HostedPlayers {
    static final class Player {
        final String id,name,movie,tv,description;
        /** Full websites refuse to be framed, so they load as the page itself. */
        final boolean page;
        Player(String id,String name,String movie,String tv,String description,boolean page){this.id=id;this.name=name;this.movie=movie;this.tv=tv;this.description=description;this.page=page;}
    }

    static final List<Player> ALL=Collections.unmodifiableList(Arrays.asList(
        new Player("Rive","Rive","https://www.rivestream.app/embed?type=movie&id={tmdb}","https://www.rivestream.app/embed?type=tv&id={tmdb}&season={season}&episode={episode}","Champagne-listed · multi-source hosted player",false),
        new Player("vidlink.pro","VidLink","https://vidlink.pro/movie/{tmdb}?autoplay=true","https://vidlink.pro/tv/{tmdb}/{season}/{episode}?autoplay=true","Hosted player · availability depends on the service",false),
        new Player("vidfast.pro","VidFast","https://vidfast.vc/movie/{tmdb}?autoplay=true","https://vidfast.vc/tv/{tmdb}/{season}/{episode}?autoplay=true","Hosted player · availability depends on the service",false),
        new Player("movy","Movy","https://www.movy.sx/movie/{tmdb}?play=true","https://www.movy.sx/tv/{tmdb}/{season}/{episode}?play=true","Champagne-listed · streaming website",true),
        new Player("bingr","Bingr","https://bingr.one/watch/movie/{tmdb}","https://bingr.one/watch/tv/{tmdb}/{season}/{episode}","Champagne-listed · streaming website",true),
        new Player("cinesrc","ShuttleTV (CineSrc)","https://cinesrc.st/embed/movie/{tmdb}","https://cinesrc.st/embed/tv/{tmdb}?s={season}&e={episode}","Champagne-listed · ShuttleTV's player",false),
        new Player("meowtv","MeowTV","https://meowtv.ru/play/movie/{tmdb}","https://meowtv.ru/play/tv/{tmdb}/{season}/{episode}","Champagne-listed · streaming website",true),
        new Player("noirx","NoirX","https://noirx.me/watch/movie/{tmdb}","https://noirx.me/watch/tv/{tmdb}?season={season}&episode={episode}","Champagne-listed · streaming website",true),
        new Player("dulo","Dulo","https://dulo.mov/watch/movie/{tmdb}",null,"Champagne-listed · films only",true),
        new Player("vidspark","PressPlayZ (Vidspark)","https://cdn.vidspark.to/movie/{tmdb}",null,"Champagne-listed · PressPlayZ's player, films only",false),
        new Player("vixsrc","VixSrc","https://vixsrc.to/movie/{tmdb}","https://vixsrc.to/tv/{tmdb}/{season}/{episode}","Hosted player · English audio by default",false),
        new Player("vidsrcsu","VidSrc.su","https://vidsrc.su/movie/{tmdb}","https://vidsrc.su/tv/{tmdb}/{season}/{episode}","Hosted player",false),
        new Player("vidrock","Vidrock","https://vidrock.net/movie/{tmdb}","https://vidrock.net/tv/{tmdb}/{season}/{episode}","Hosted player",false),
        new Player("vidsrcto","VidSrc.to","https://vidsrc.to/embed/movie/{tmdb}","https://vidsrc.to/embed/tv/{tmdb}/{season}/{episode}","Hosted player",false),
        new Player("2embed","2Embed","https://www.2embed.cc/embed/{tmdb}","https://www.2embed.cc/embedtv/{tmdb}&s={season}&e={episode}","Hosted player",false),
        new Player("videasy","Videasy","https://player.videasy.to/movie/{tmdb}","https://player.videasy.to/tv/{tmdb}/{season}/{episode}","Hosted player",false)
    ));

    static Player find(String id){for(Player p:ALL)if(p.id.equals(id))return p;return null;}

    /** Returns null when the title lacks an identifier this player needs. */
    static String url(Player p,boolean series,String tmdb,String imdb,String season,String episode){
        String template=series?p.tv:p.movie;
        if(template==null||series&&(season==null||episode==null))return null;
        if(template.contains("{tmdb}")&&!tmdb.matches("[0-9]+"))return null;
        if(template.contains("{imdb}")&&!imdb.matches("tt[0-9]+"))return null;
        return template.replace("{tmdb}",tmdb).replace("{imdb}",imdb).replace("{season}",series?season:"").replace("{episode}",series?episode:"");
    }
}
