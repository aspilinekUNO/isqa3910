"""
Migration script: Load information_tree.json into the configured database

This script works with BOTH local SQLite and Azure SQL Database.

It:
1. Reads the information_tree.json file
2. Parses the hierarchical structure
3. Inserts data into Categories, Topics, and Resources tables
4. Maintains referential integrity

Database Selection:
- If USE_AZURE_SQL=true or AZURE_SQL_SERVER is set → Uses Azure SQL Database
- Otherwise → Uses local SQLite database (default)

Usage:
  # Use default database (local SQLite)
  python3 migrate_to_azure.py

  # Force Azure SQL
  USE_AZURE_SQL=true python3 migrate_to_azure.py
"""

import json
import sys
import os
from pathlib import Path
from typing import Optional
from datetime import datetime
from dotenv import load_dotenv

# Load environment variables from .env file if it exists
load_dotenv()

# Assuming you have the same database connection setup
sys.path.insert(0, str(Path(__file__).parent / "backend"))

from backend.app.database import get_connection, get_db_mode


class InformationTreeMigration:
    
    def __init__(self):
        self.category_id_map = {}  # Maps category labels to their IDs
        self.topic_id_map = {}     # Maps topic labels to their IDs
        self.inserted_count = {
            'categories': 0,
            'topics': 0,
            'resources': 0
        }
    
    def load_json_data(self, json_file: Path) -> dict:
        """Load the information_tree.json file"""
        with open(json_file, 'r', encoding='utf-8') as f:
            return json.load(f)
    
    def insert_category(self, label: str, parent_id: Optional[int] = None, 
                       path: str = "", sort_order: int = 0) -> int:
        """Insert a category and return its ID"""
        try:
            with get_connection() as conn:
                cursor = conn.cursor()
                
                cursor.execute("""
                    INSERT INTO [dbo].[Categories]
                        ([ParentCategoryID], [CategoryLabel], [CategoryPath], [SortOrder], [IsActive])
                    VALUES (?, ?, ?, ?, 1)
                """, parent_id, label, path, sort_order)
                
                conn.commit()
                
                # Get the inserted ID
                cursor.execute("SELECT @@IDENTITY AS last_id")
                result = cursor.fetchone()
                category_id = result[0]
                
                self.category_id_map[label] = category_id
                self.inserted_count['categories'] += 1
                
                print(f"✓ Inserted Category: {label} (ID: {category_id})")
                return category_id
        
        except Exception as e:
            print(f"✗ Error inserting category '{label}': {e}")
            raise
    
    def insert_topic(self, label: str, category_id: int, coverage: str = "needs_source_mapping",
                    path: str = "", sort_order: int = 0) -> int:
        """Insert a topic and return its ID"""
        try:
            with get_connection() as conn:
                cursor = conn.cursor()
                
                cursor.execute("""
                    INSERT INTO [dbo].[Topics]
                        ([CategoryID], [TopicLabel], [TopicPath], [Coverage], [SortOrder], [IsActive])
                    VALUES (?, ?, ?, ?, ?, 1)
                """, category_id, label, path, coverage, sort_order)
                
                conn.commit()
                
                # Get the inserted ID
                cursor.execute("SELECT @@IDENTITY AS last_id")
                result = cursor.fetchone()
                topic_id = result[0]
                
                self.topic_id_map[label] = topic_id
                self.inserted_count['topics'] += 1
                
                print(f"  ✓ Inserted Topic: {label} (ID: {topic_id})")
                return topic_id
        
        except Exception as e:
            print(f"  ✗ Error inserting topic '{label}': {e}")
            raise
    
    def insert_resource(self, external_id: str, topic_id: int, name: Optional[str] = None) -> int:
        """Insert a resource and return its ID"""
        try:
            with get_connection() as conn:
                cursor = conn.cursor()
                
                cursor.execute("""
                    INSERT INTO [dbo].[Resources]
                        ([TopicID], [ResourceExternalID], [ResourceName], [IsActive])
                    VALUES (?, ?, ?, 1)
                """, topic_id, external_id, name or external_id)
                
                conn.commit()
                
                # Get the inserted ID
                cursor.execute("SELECT @@IDENTITY AS last_id")
                result = cursor.fetchone()
                resource_id = result[0]
                
                self.inserted_count['resources'] += 1
                return resource_id
        
        except Exception as e:
            print(f"    ✗ Error inserting resource '{external_id}': {e}")
            raise
    
    def process_tree(self, data: dict):
        """Process the hierarchical tree structure from JSON"""
        categories = data.get('categories', [])
        
        for category_idx, category in enumerate(categories):
            category_label = category.get('label', f'Category_{category_idx}')
            
            # Insert top-level category
            category_path = str(len(self.category_id_map) + 1)
            category_id = self.insert_category(
                category_label, 
                parent_id=None,
                path=category_path,
                sort_order=category_idx
            )
            
            # Process subcategories (sections)
            children = category.get('children', [])
            for child_idx, child in enumerate(children):
                child_label = child.get('label', f'Section_{child_idx}')
                child_path = f"{category_path}/{len(self.category_id_map) + 1}"
                
                child_category_id = self.insert_category(
                    child_label,
                    parent_id=category_id,
                    path=child_path,
                    sort_order=child_idx
                )
                
                # Process topics
                topics = child.get('topics', [])
                for topic_idx, topic in enumerate(topics):
                    topic_label = topic.get('label', f'Topic_{topic_idx}')
                    topic_path = f"{child_path}/{len(self.topic_id_map) + 1}"
                    coverage = topic.get('coverage', 'needs_source_mapping')
                    
                    topic_id = self.insert_topic(
                        topic_label,
                        child_category_id,
                        coverage=coverage,
                        path=topic_path,
                        sort_order=topic_idx
                    )
                    
                    # Process resources
                    resource_ids = topic.get('resource_ids', [])
                    for resource_id in resource_ids:
                        self.insert_resource(resource_id, topic_id)
    
    def migrate(self, json_file_path: str):
        """Execute the full migration"""
        json_path = Path(json_file_path)
        
        if not json_path.exists():
            print(f"Error: File not found: {json_path}")
            return False
        
        print(f"\n{'='*60}")
        print(f"Starting Information Tree Migration")
        print(f"Database Mode: {get_db_mode().upper()}")
        print(f"Source file: {json_path}")
        print(f"{'='*60}\n")
        
        try:
            # Load JSON
            print("Loading JSON data...")
            data = self.load_json_data(json_path)
            print(f"✓ JSON loaded successfully\n")
            
            # Process the tree
            print("Processing tree structure...\n")
            self.process_tree(data)
            
            # Print summary
            print(f"\n{'='*60}")
            print(f"Migration Summary:")
            print(f"  Categories inserted: {self.inserted_count['categories']}")
            print(f"  Topics inserted: {self.inserted_count['topics']}")
            print(f"  Resources inserted: {self.inserted_count['resources']}")
            print(f"{'='*60}\n")
            
            return True
        
        except Exception as e:
            print(f"\n✗ Migration failed: {e}")
            return False


def main():
    """Entry point for the migration script"""
    json_file = Path(__file__).parent / "information_tree.json"
    
    migrator = InformationTreeMigration()
    success = migrator.migrate(str(json_file))
    
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
