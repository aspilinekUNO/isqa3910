"""
Enhanced database utilities for Azure SQL Database with Information Tree and Users

Provides methods for:
- User management (registration, login, preferences)
- Tree search operations
- Search history tracking
- Analytics logging
"""

from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta
import struct
import os
import pyodbc
from azure.identity import DefaultAzureCredential


class AzureDatabaseClient:
    """Client for interacting with Azure SQL Database"""
    
    def __init__(self):
        self.credential = DefaultAzureCredential(
            managed_identity_client_id=os.getenv("AZURE_CLIENT_ID")
        )
    
    def get_connection(self):
        """Get a connection to Azure SQL Database with token-based auth"""
        token = self.credential.get_token(
            "https://database.windows.net/.default"
        ).token

        token_bytes = token.encode("utf-16-le")
        token_struct = struct.pack(
            "<I", len(token_bytes)
        ) + token_bytes

        connection_string = (
            "Driver={ODBC Driver 18 for SQL Server};"
            f"Server=tcp:{os.environ['AZURE_SQL_SERVER']},1433;"
            f"Database={os.environ['AZURE_SQL_DATABASE']};"
            "Encrypt=yes;"
            "TrustServerCertificate=no;"
            "Connection Timeout=30;"
        )

        return pyodbc.connect(
            connection_string,
            attrs_before={1256: token_struct}
        )
    
    # ========== USER MANAGEMENT ==========
    
    def create_user(self, user_identifier: str, display_name: str, 
                   email: str, role: str = "user", school: str = None) -> Optional[int]:
        """Create a new user in the database"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                cursor.execute("""
                    INSERT INTO [dbo].[Users]
                        ([UserIdentifier], [DisplayName], [Email], [Role], [School], [IsActive])
                    VALUES (?, ?, ?, ?, ?, 1)
                """, user_identifier, display_name, email, role, school)
                
                conn.commit()
                
                cursor.execute("SELECT @@IDENTITY AS user_id")
                result = cursor.fetchone()
                return result[0] if result else None
        
        except pyodbc.IntegrityError as e:
            print(f"User already exists: {user_identifier}")
            return None
        except Exception as e:
            print(f"Error creating user: {e}")
            raise
    
    def get_user_by_identifier(self, user_identifier: str) -> Optional[Dict[str, Any]]:
        """Get user by user identifier"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                cursor.execute("""
                    SELECT [UserID], [UserIdentifier], [DisplayName], [Email], [Role], [School], 
                           [IsActive], [CreatedDate], [LastLoginDate]
                    FROM [dbo].[Users]
                    WHERE [UserIdentifier] = ? AND [IsActive] = 1
                """, user_identifier)
                
                row = cursor.fetchone()
                if not row:
                    return None
                
                return {
                    'user_id': row[0],
                    'user_identifier': row[1],
                    'display_name': row[2],
                    'email': row[3],
                    'role': row[4],
                    'school': row[5],
                    'is_active': row[6],
                    'created_date': row[7],
                    'last_login_date': row[8]
                }
        except Exception as e:
            print(f"Error getting user: {e}")
            raise
    
    def get_user_by_id(self, user_id: int) -> Optional[Dict[str, Any]]:
        """Get user by user ID"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                cursor.execute("""
                    SELECT [UserID], [UserIdentifier], [DisplayName], [Email], [Role], [School], 
                           [IsActive], [CreatedDate], [LastLoginDate]
                    FROM [dbo].[Users]
                    WHERE [UserID] = ? AND [IsActive] = 1
                """, user_id)
                
                row = cursor.fetchone()
                if not row:
                    return None
                
                return {
                    'user_id': row[0],
                    'user_identifier': row[1],
                    'display_name': row[2],
                    'email': row[3],
                    'role': row[4],
                    'school': row[5],
                    'is_active': row[6],
                    'created_date': row[7],
                    'last_login_date': row[8]
                }
        except Exception as e:
            print(f"Error getting user: {e}")
            raise
    
    def update_last_login(self, user_id: int) -> bool:
        """Update the last login timestamp for a user"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                cursor.execute("""
                    UPDATE [dbo].[Users]
                    SET [LastLoginDate] = GETDATE(), [ModifiedDate] = GETDATE()
                    WHERE [UserID] = ?
                """, user_id)
                
                conn.commit()
                return True
        except Exception as e:
            print(f"Error updating last login: {e}")
            return False
    
    def get_user_preferences(self, user_id: int) -> Optional[Dict[str, Any]]:
        """Get user preferences"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                cursor.execute("""
                    SELECT [PreferenceID], [Theme], [NotificationsEnabled], 
                           [SavedFilters], [PreferredCategory], [ModifiedDate]
                    FROM [dbo].[UserPreferences]
                    WHERE [UserID] = ?
                """, user_id)
                
                row = cursor.fetchone()
                if not row:
                    return None
                
                return {
                    'preference_id': row[0],
                    'theme': row[1],
                    'notifications_enabled': row[2],
                    'saved_filters': row[3],
                    'preferred_category': row[4],
                    'modified_date': row[5]
                }
        except Exception as e:
            print(f"Error getting user preferences: {e}")
            raise
    
    # ========== TREE SEARCH ==========
    
    def search_topics(self, search_term: str, limit: int = 50) -> List[Dict[str, Any]]:
        """Search topics by keyword"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                cursor.execute("""
                    EXEC [dbo].[sp_SearchTopics] @SearchTerm = ?
                """, search_term)
                
                results = []
                for row in cursor.fetchall():
                    results.append({
                        'category_id': row[0],
                        'category': row[1],
                        'category_path': row[2],
                        'topic_id': row[3],
                        'topic': row[4],
                        'topic_path': row[5],
                        'coverage': row[6],
                        'resource_count': row[7]
                    })
                
                return results[:limit]
        except Exception as e:
            print(f"Error searching topics: {e}")
            raise
    
    def get_category_tree(self, category_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """Get the category tree structure"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                cursor.execute("""
                    EXEC [dbo].[sp_GetCategoryTree] @CategoryID = ?
                """, category_id)
                
                results = []
                for row in cursor.fetchall():
                    results.append({
                        'category_id': row[0],
                        'parent_category_id': row[1],
                        'label': row[2],
                        'path': row[3],
                        'level': row[4],
                        'full_path': row[5]
                    })
                
                return results
        except Exception as e:
            print(f"Error getting category tree: {e}")
            raise
    
    def get_topics_by_category(self, category_id: int) -> List[Dict[str, Any]]:
        """Get all topics under a specific category"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                cursor.execute("""
                    SELECT t.[TopicID], t.[TopicLabel], t.[Coverage], 
                           COUNT(r.[ResourceID]) AS ResourceCount
                    FROM [dbo].[Topics] t
                    LEFT JOIN [dbo].[Resources] r ON t.[TopicID] = r.[TopicID]
                    WHERE t.[CategoryID] = ? AND t.[IsActive] = 1
                    GROUP BY t.[TopicID], t.[TopicLabel], t.[Coverage]
                    ORDER BY t.[TopicLabel]
                """, category_id)
                
                results = []
                for row in cursor.fetchall():
                    results.append({
                        'topic_id': row[0],
                        'topic': row[1],
                        'coverage': row[2],
                        'resource_count': row[3]
                    })
                
                return results
        except Exception as e:
            print(f"Error getting topics: {e}")
            raise
    
    def get_resources_by_topic(self, topic_id: int) -> List[Dict[str, Any]]:
        """Get all resources for a specific topic"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                cursor.execute("""
                    SELECT [ResourceID], [ResourceExternalID], [ResourceName], [ResourceType]
                    FROM [dbo].[Resources]
                    WHERE [TopicID] = ? AND [IsActive] = 1
                    ORDER BY [ResourceExternalID]
                """, topic_id)
                
                results = []
                for row in cursor.fetchall():
                    results.append({
                        'resource_id': row[0],
                        'resource_id_external': row[1],
                        'resource_name': row[2],
                        'resource_type': row[3]
                    })
                
                return results
        except Exception as e:
            print(f"Error getting resources: {e}")
            raise
    
    # ========== ANALYTICS & HISTORY ==========
    
    def log_search(self, user_id: int, search_query: str, 
                   search_topic: Optional[str] = None, result_count: int = 0) -> bool:
        """Log a search query to history and analytics"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                cursor.execute("""
                    EXEC [dbo].[sp_LogSearch] 
                        @UserID = ?,
                        @SearchQuery = ?,
                        @SearchTopic = ?,
                        @ResultCount = ?
                """, user_id, search_query, search_topic, result_count)
                
                conn.commit()
                return True
        except Exception as e:
            print(f"Error logging search: {e}")
            return False
    
    def get_search_history(self, user_id: int, limit: int = 50) -> List[Dict[str, Any]]:
        """Get search history for a user"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                cursor.execute("""
                    SELECT TOP ? [SearchHistoryID], [SearchQuery], [SearchTopic], 
                           [ResultCount], [SearchDate]
                    FROM [dbo].[UserSearchHistory]
                    WHERE [UserID] = ?
                    ORDER BY [SearchDate] DESC
                """, limit, user_id)
                
                results = []
                for row in cursor.fetchall():
                    results.append({
                        'search_id': row[0],
                        'query': row[1],
                        'topic': row[2],
                        'result_count': row[3],
                        'search_date': row[4]
                    })
                
                return results
        except Exception as e:
            print(f"Error getting search history: {e}")
            raise
    
    def get_trending_searches(self, days: int = 30, limit: int = 20) -> List[Dict[str, Any]]:
        """Get trending searches across all users"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                cursor.execute("""
                    SELECT TOP ? [SearchQuery], COUNT(*) AS SearchCount, 
                           AVG(CAST([ResultCount] AS FLOAT)) AS AvgResults
                    FROM [dbo].[SearchAnalytics]
                    WHERE [SearchDate] >= DATEADD(day, -?, GETDATE())
                    GROUP BY [SearchQuery]
                    ORDER BY SearchCount DESC
                """, limit, days)
                
                results = []
                for row in cursor.fetchall():
                    results.append({
                        'query': row[0],
                        'search_count': row[1],
                        'avg_results': row[2]
                    })
                
                return results
        except Exception as e:
            print(f"Error getting trending searches: {e}")
            raise


# Global client instance
_db_client = None


def get_database_client() -> AzureDatabaseClient:
    """Get or create the global database client"""
    global _db_client
    if _db_client is None:
        _db_client = AzureDatabaseClient()
    return _db_client
