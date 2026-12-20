// Typst template for JobInTheBag. The dollar placeholders are filled by jobinthebag.resume.render; every text value
// arrives as a Typst string literal, so nothing in the resume is read as markup.
#set document(title: $doc_title, author: $doc_author)
#set page(paper: "$paper", margin: (x: 15mm, y: 13mm))
#set text(font: ("Arial", "Liberation Sans", "Helvetica"), size: 9.6pt)
#set par(leading: 0.5em, spacing: 0.55em)
#set list(indent: 0.4em, body-indent: 0.5em, spacing: 0.4em)
#show heading.where(level: 1): it => block(below: 0.2em, text(size: 20pt, weight: "bold", it.body))
#show heading.where(level: 2): it => block(above: 0.9em, below: 0.4em, width: 100%, stroke: (bottom: 0.7pt + luma(60)), inset: (bottom: 2pt), text(size: 10.5pt, weight: "bold", tracking: 0.04em, upper(it.body)))
#show heading.where(level: 3): it => block(above: 0.6em, below: 0.1em, sticky: true, text(size: 10pt, weight: "bold", it.body))

$body
