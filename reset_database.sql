-- =====================================================
-- Database Reset Script: Drop all objects cleanly
-- Run this BEFORE running azure_schema.sql if you need a clean slate
-- =====================================================

-- Drop views first (they depend on tables)
BEGIN TRY DROP VIEW [dbo].[vwTopicsWithResources]; END TRY BEGIN CATCH END CATCH
BEGIN TRY DROP VIEW [dbo].[vwCategoryHierarchy]; END TRY BEGIN CATCH END CATCH

-- Drop stored procedures
BEGIN TRY DROP PROCEDURE [dbo].[sp_SearchTopics]; END TRY BEGIN CATCH END CATCH
BEGIN TRY DROP PROCEDURE [dbo].[sp_GetCategoryTree]; END TRY BEGIN CATCH END CATCH
BEGIN TRY DROP PROCEDURE [dbo].[sp_LogSearch]; END TRY BEGIN CATCH END CATCH

-- Drop full-text indexes (must be done before dropping catalog)
BEGIN TRY DROP FULLTEXT INDEX ON [dbo].[Categories]; END TRY BEGIN CATCH END CATCH
BEGIN TRY DROP FULLTEXT INDEX ON [dbo].[Topics]; END TRY BEGIN CATCH END CATCH

-- Drop full-text catalog
BEGIN TRY DROP FULLTEXT CATALOG ftCatalog; END TRY BEGIN CATCH END CATCH

-- Drop all tables
BEGIN TRY DROP TABLE [dbo].[ChatHistory]; END TRY BEGIN CATCH END CATCH
BEGIN TRY DROP TABLE [dbo].[Bookmarks]; END TRY BEGIN CATCH END CATCH
BEGIN TRY DROP TABLE [dbo].[feedback]; END TRY BEGIN CATCH END CATCH
BEGIN TRY DROP TABLE [dbo].[TreeAuditLog]; END TRY BEGIN CATCH END CATCH
BEGIN TRY DROP TABLE [dbo].[SearchAnalytics]; END TRY BEGIN CATCH END CATCH
BEGIN TRY DROP TABLE [dbo].[Resources]; END TRY BEGIN CATCH END CATCH
BEGIN TRY DROP TABLE [dbo].[UserSearchHistory]; END TRY BEGIN CATCH END CATCH
BEGIN TRY DROP TABLE [dbo].[UserSessions]; END TRY BEGIN CATCH END CATCH
BEGIN TRY DROP TABLE [dbo].[UserPreferences]; END TRY BEGIN CATCH END CATCH
BEGIN TRY DROP TABLE [dbo].[UserIdentities]; END TRY BEGIN CATCH END CATCH
BEGIN TRY DROP TABLE [dbo].[Topics]; END TRY BEGIN CATCH END CATCH
BEGIN TRY DROP TABLE [dbo].[Categories]; END TRY BEGIN CATCH END CATCH
BEGIN TRY DROP TABLE [dbo].[Users]; END TRY BEGIN CATCH END CATCH

-- Drop database roles
BEGIN TRY DROP ROLE db_search_reader; END TRY BEGIN CATCH END CATCH
BEGIN TRY DROP ROLE db_user_manager; END TRY BEGIN CATCH END CATCH

PRINT 'Database reset complete - all objects dropped. Ready for fresh schema creation.';

GO
