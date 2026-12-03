def text($max): type == "string" and length > 0 and length <= $max and (test("[[:cntrl:]]") | not);
def https: text(2048) and test("^https://[A-Za-z0-9.-]+([/?#]|$)") and (test("[[:space:]<>]") | not);
def link: type == "object" and (keys == ["label","url"] or keys == ["detail","label","url"]) and
  (.label | text(160)) and ((has("detail") | not) or (.detail | text(500))) and
  (.url | https);
def block: type == "object" and (
  (keys == ["kind","text"] and (.kind == "paragraph" or .kind == "subheading") and (.text | text(1600))) or
  (keys == ["items","kind"] and (.kind == "steps" or .kind == "bullets") and
    (.items | type == "array" and length >= 1 and length <= 24 and all(.[]; text(1200)))) or
  (keys == ["kind","links"] and .kind == "links" and (.links | type == "array" and length >= 1 and length <= 12 and all(.[]; link))));
def column: type == "object" and (keys - ["heading","headingUrl","links","intro","practice","blocks"] | length == 0) and (.heading | text(160)) and
  ((has("headingUrl") | not) or (.headingUrl | https)) and
  (.links | type == "array" and length <= 12 and all(.[]; link)) and
  ((has("blocks") | not) or (.blocks | type == "array" and length >= 1 and length <= 28 and all(.[]; block))) and
  ((.links|length) > 0 or has("blocks") or has("headingUrl")) and
  ((has("intro") | not) or (.intro | text(450))) and ((has("practice") | not) or (.practice | text(450)));
def link_list: "<ul>\([.[] | "<li><a href=\"\(.url | @html)\">\(.label | @html)</a>" +
  (if has("detail") then " - \(.detail | @html)" else "" end) + "</li>"] | join(""))</ul>";
def block_html:
  if .kind == "paragraph" then "<p>\(.text | @html)</p>"
  elif .kind == "subheading" then "<h3>\(.text | @html)</h3>"
  elif .kind == "links" then (.links|link_list)
  else (if .kind == "steps" then "ol" else "ul" end) as $tag |
    "<\($tag)>\([.items[] | "<li>\(. | @html)</li>"] | join(""))</\($tag)>"
  end;
def content:
  (if has("headingUrl") then "<h2><a href=\"\(.headingUrl | @html)\">\(.heading | @html)</a></h2>"
   else "<h2>\(.heading | @html)</h2>" end) +
  (if has("intro") then "<p>\(.intro | @html)</p>" else "" end) +
  ([.blocks[]? | block_html] | join("")) +
  (if (.links|length)>0 then (.links|link_list) else "" end) +
  (if has("practice") then "<p>\(.practice | @html)</p>" else "" end);
if length != 1 then error("Expected one JSON object") else .[0] end
| if type != "object" or (keys != ["columns","name","title"] and keys != ["name","sections","title"]) or
    (.name | type != "string" or (test("^[A-Za-z0-9][A-Za-z0-9-]{0,78}\\.aspx$") | not)) or
    (.title | text(160) | not) or
    ((.sections // [.columns]) | type != "array" or length < 1 or length > 3 or
      (all(.[]; type == "array" and length >= 1 and length <= 2 and all(.[]; column)) | not))
  then error("Invalid page spec: expected name, title and one to three sections of one or two link columns")
  else . end
| (.sections // [.columns]) as $sections
| {"@odata.type":"#microsoft.graph.sitePage",name,title,pageLayout:"article",showComments:false,
   showRecommendedPages:false,
   canvasLayout:{horizontalSections:[$sections | to_entries[] | .key as $section | .value as $columns |
     {id:($section+1|tostring),layout:(if ($columns|length)==2 then "twoColumns" else "oneColumn" end),emphasis:"none",
     columns:[$columns | to_entries[] | {id:(.key+1|tostring),width:(12/($columns|length)),
       webparts:[{"@odata.type":"#microsoft.graph.textWebPart",id:("00000000-0000-4000-8000-00000000000"+($section*2+.key+1|tostring)),innerHtml:(.value|content)}]}]}]}}
