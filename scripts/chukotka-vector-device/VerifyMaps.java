import java.nio.file.*;
import java.util.*;
import javax.xml.parsers.DocumentBuilderFactory;
import org.w3c.dom.Element;
import org.mapsforge.core.model.*;
import org.mapsforge.map.datastore.*;
import org.mapsforge.map.reader.*;

class VerifyMaps {
    static void require(boolean passed, String failure) {
        if (!passed) throw new IllegalStateException(failure);
    }
    static int tx(double lon, int n) { return (int)Math.floor((lon+180)/360*n); }
    static int ty(double lat, int n) {
        double r = Math.toRadians(lat);
        return (int)Math.floor((1-Math.log(Math.tan(Math.PI/4+r/2))/Math.PI)/2*n);
    }
    static Tile tile(double lat,double lon,int z) { return new Tile(tx(lon,1<<z),ty(lat,1<<z),(byte)z,256); }
    static boolean highway(Way way) { return way.tags.stream().anyMatch(t -> t.key.equals("highway") && !t.value.isBlank()); }
    static boolean highway(MapReadResult result) { return result != null && result.ways.stream().anyMatch(VerifyMaps::highway); }
    static double distanceM(double lat, double lon, LatLong node) {
        return 111_200 * Math.hypot(lat-node.latitude,(lon-node.longitude)*Math.cos(Math.toRadians(lat)));
    }
    static class Source {
        Map<String,LatLong> nodes = new HashMap<>();
        Map<String,List<String>> uses = new HashMap<>();
        Map<String,Map<String,Set<String>>> waysByClassNode = new HashMap<>();
        Source(Path osm) throws Exception {
            var f = DocumentBuilderFactory.newInstance();
            f.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);
            var doc = f.newDocumentBuilder().parse(osm.toFile());
            var rawNodes = doc.getElementsByTagName("node");
            for (int i=0;i<rawNodes.getLength();i++) {
                var node=(Element)rawNodes.item(i);
                nodes.put(node.getAttribute("id"), new LatLong(Double.parseDouble(node.getAttribute("lat")), Double.parseDouble(node.getAttribute("lon"))));
            }
            var ways = doc.getElementsByTagName("way");
            for (int i=0;i<ways.getLength();i++) {
                var way=(Element)ways.item(i);
                var tags=way.getElementsByTagName("tag");
                String highway=null;
                for (int j=0;j<tags.getLength();j++) {
                    var tag=(Element)tags.item(j);
                    if (tag.getAttribute("k").equals("highway")) highway=tag.getAttribute("v");
                }
                require(highway != null && !highway.isBlank(), "Unexpected non-road way");
                var nds=way.getElementsByTagName("nd");
                require(nds.getLength()>=2,"Invalid source way "+way.getAttribute("id"));
                List<String> refs=new ArrayList<>();
                for (int j=0;j<nds.getLength();j++) {
                    String ref=((Element)nds.item(j)).getAttribute("ref");
                    var coord=nodes.get(ref);
                    require(coord != null,"Missing retained OSM node "+ref);
                    refs.add(ref);
                    // Class+microdegree coordinate (writer stores microdegrees).
                    waysByClassNode.computeIfAbsent(highway,k -> new HashMap<>())
                        .computeIfAbsent(q(coord),k -> new HashSet<>()).add(way.getAttribute("id"));
                }
                uses.put(way.getAttribute("id"),refs);
            }
            require(!uses.isEmpty(),"No OSM road ways");
        }
    }
    static String q(LatLong point) {
        return Math.round(point.latitude*100_000)+"/"+Math.round(point.longitude*100_000);
    }
    public static void main(String[] args) throws Exception {
        require(args.length==3,"VerifyMaps output source-xml bounds.tsv");
        var bounds=Files.readAllLines(Path.of(args[2]));
        for (String line: bounds) {
            var t=line.split("\\t");
            String name=t[0];
            double south=Double.parseDouble(t[1]), west=Double.parseDouble(t[2]);
            double north=Double.parseDouble(t[3]), east=Double.parseDouble(t[4]);
            double lat=Double.parseDouble(t[5]), lon=Double.parseDouble(t[6]);
            var p=Path.of(args[0],name+"-roads-pilot.map");
            var source=new Source(Path.of(args[1],name+".osm"));
            var map=new MapFile(p.toFile());
            try {
                var box=map.boundingBox();
                require(Math.abs(box.minLatitude-south)<2e-6&&Math.abs(box.maxLatitude-north)<2e-6&&
                    Math.abs(box.minLongitude-west)<2e-6&&Math.abs(box.maxLongitude-east)<2e-6,name+": exact map bounds");
                require(box.maxLongitude-box.minLongitude<1&&box.minLongitude*box.maxLongitude>=0,name+": non-wrapping local coverage");
                var info=map.getMapFileInfo();
                require(info.comment.contains("OpenStreetMap contributors")&&info.comment.contains("ODbL"),name+": embedded attribution");
                System.out.printf(Locale.ROOT,"%s bytes=%d bbox=%.6f,%.6f,%.6f,%.6f input-highways=%d input-nodes=%d%n",
                    name,Files.size(p),box.minLatitude,box.minLongitude,box.maxLatitude,box.maxLongitude,source.uses.size(),source.nodes.size());
                for(int zoom: new int[]{13,16}) {
                    var t0=tile(lat,lon,zoom);
                    int roads=0, matchedWays=0; double nearest=Double.POSITIVE_INFINITY;
                    Set<String> classes=new TreeSet<>();
                    for(int dx=-1;dx<=1;dx++) for(int dy=-1;dy<=1;dy++) {
                        Tile t1=new Tile(t0.tileX+dx,t0.tileY+dy,(byte)zoom,256);
                        if (!map.supportsTile(t1)) continue;
                        var result=map.readMapData(t1);
                        if (result==null) continue;
                        for(var w: result.ways) if(highway(w)) {
                            String klass=w.tags.stream().filter(k->k.key.equals("highway")).findFirst().orElseThrow().value;
                            classes.add(klass);
                            roads++;
                            Map<String,Set<String>> matchingSourceWays=new HashMap<>();
                            for(var seg:w.latLongs) for(var pt:seg) {
                                nearest=Math.min(nearest,distanceM(lat,lon,pt));
                                for(var id:source.waysByClassNode.getOrDefault(klass,Map.of()).getOrDefault(q(pt),Set.of()))
                                    matchingSourceWays.computeIfAbsent(id,k -> new HashSet<>()).add(q(pt));
                            }
                            if(matchingSourceWays.values().stream().anyMatch(nodes -> nodes.size()>=2)) matchedWays++;
                        }
                    }
                    require(roads>0&&matchedWays>0&&nearest<1_000,name+": measured source highway positive z="+zoom+" roads="+roads+" matched="+matchedWays+" nearest="+nearest);
                    var adjacent=tile(lat,east+0.12,zoom);
                    require(!map.supportsTile(adjacent)&&!highway(map.readMapData(adjacent)),name+": local east negative z="+zoom);
                    var outside=tile(lat,0,zoom);
                    require(!map.supportsTile(outside)&&!highway(map.readMapData(outside)),name+": Greenwich negative z="+zoom);
                    for(String other:bounds) {
                        var o=other.split("\\t");
                        if(o[0].equals(name))continue;
                        var abroad=tile(Double.parseDouble(o[5]),Double.parseDouble(o[6]),zoom);
                        require(!map.supportsTile(abroad)&&!highway(map.readMapData(abroad)),name+": other-center negative z="+zoom);
                    }
                    System.out.printf(Locale.ROOT,"  PASS z=%d highway-tile-instances=%d matching-two-source-nodes=%d nearest-road-node=%.1fm classes=%s outside-coverage=4/4%n",
                        zoom,roads,matchedWays,nearest,classes);
                }
            } finally { map.close(); }
        }
        System.out.println("PASS: 3 actual Mapsforge map files / 6 positive zoom probes / 24 negative outside-coverage probes.");
    }
}
