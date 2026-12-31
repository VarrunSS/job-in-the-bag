// Typst template for JobInTheBag. The dollar placeholders are filled by jobinthebag.resume.render; every text value
// arrives as a Typst string literal, so nothing in the resume is read as markup.
#set document(title: $doc_title, author: $doc_author)
#set page(paper: "$paper", margin: (x: ${side}mm, y: ${top}mm))
#set text(font: ($font, "Carlito", "Arial", "Liberation Sans", "Helvetica"), size: ${size}pt, fill: rgb("$text_color"))
#set par(leading: 0.5em, spacing: 0.55em)
#set list(marker: [#$bullet], indent: 0.4em, body-indent: 0.5em, spacing: 0.4em)
#show heading.where(level: 1): it => block(below: 0.2em, width: 100%, align($name_align, text(font: ($heading_font, "Carlito", "Arial", "Liberation Sans", "Helvetica"), size: ${name_size}pt, weight: "$name_weight", fill: rgb("$name_color"), $name_words)))
#show heading.where(level: 2): it => block(above: 0.9em, below: 0.4em, width: 100%, stroke: $rule, inset: (y: 2pt), align($section_align, text(font: ($heading_font, "Carlito", "Arial", "Liberation Sans", "Helvetica"), size: ${section_size}pt, weight: "$section_weight", fill: rgb("$accent"), $section_words)))
#show heading.where(level: 3): it => block(above: 0.6em, below: 0.1em, sticky: true, text(weight: "$entry_weight", fill: rgb("$entry_color"), it.body))

$body
