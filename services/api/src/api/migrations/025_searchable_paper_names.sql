-- Jimmy now calls papers by their own names. These were made searchable under their file names.
UPDATE items SET name = p.research_paper_name
FROM research_papers p
WHERE items.type = 'RESEARCH_PAPER' AND items.source_id = p.id AND p.research_paper_name IS NOT NULL;
