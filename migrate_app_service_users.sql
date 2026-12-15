-- Preserve existing users and chats while enabling App Service identity links.
SET ANSI_NULLS ON;
SET ANSI_PADDING ON;
SET ANSI_WARNINGS ON;
SET ARITHABORT ON;
SET CONCAT_NULL_YIELDS_NULL ON;
SET QUOTED_IDENTIFIER ON;
SET NUMERIC_ROUNDABORT OFF;
GO

SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF OBJECT_ID(N'dbo.Users', N'U') IS NULL
    THROW 50000, 'Users table not found. Create the base schema first.', 1;

IF COL_LENGTH('dbo.Users', 'EntraObjectID') IS NULL
    ALTER TABLE [dbo].[Users] ADD [EntraObjectID] NVARCHAR(36) NULL;

IF EXISTS (SELECT 1 FROM sys.columns
           WHERE object_id = OBJECT_ID(N'dbo.Users') AND name = N'Email' AND is_nullable = 0)
BEGIN
    DECLARE @constraint sysname;
    SELECT @constraint = kc.name
    FROM sys.key_constraints kc
    JOIN sys.index_columns ic ON ic.object_id = kc.parent_object_id AND ic.index_id = kc.unique_index_id
    JOIN sys.columns c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
    WHERE kc.parent_object_id = OBJECT_ID(N'dbo.Users') AND kc.type = 'UQ'
      AND c.name = N'Email'
      AND (SELECT COUNT(*) FROM sys.index_columns ix
           WHERE ix.object_id = kc.parent_object_id AND ix.index_id = kc.unique_index_id
             AND ix.key_ordinal > 0) = 1;
    IF @constraint IS NOT NULL
    BEGIN
        DECLARE @drop_constraint_sql NVARCHAR(MAX) =
            N'ALTER TABLE [dbo].[Users] DROP CONSTRAINT ' + QUOTENAME(@constraint);
        EXEC sys.sp_executesql @drop_constraint_sql;
    END;
    IF EXISTS (SELECT 1 FROM sys.indexes WHERE object_id = OBJECT_ID(N'dbo.Users') AND name = N'idx_email')
        DROP INDEX [idx_email] ON [dbo].[Users];
    ALTER TABLE [dbo].[Users] ALTER COLUMN [Email] NVARCHAR(255) NULL;
END;

GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id = OBJECT_ID(N'dbo.Users') AND name = N'ux_users_entra_object_id')
    CREATE UNIQUE INDEX [ux_users_entra_object_id]
        ON [dbo].[Users] ([EntraObjectID]) WHERE [EntraObjectID] IS NOT NULL;

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id = OBJECT_ID(N'dbo.Users') AND name = N'ux_users_email')
    CREATE UNIQUE INDEX [ux_users_email] ON [dbo].[Users] ([Email]) WHERE [Email] IS NOT NULL;

IF OBJECT_ID(N'dbo.UserIdentities', N'U') IS NULL
BEGIN
    CREATE TABLE [dbo].[UserIdentities] (
        [TenantID] NVARCHAR(36) NOT NULL,
        [ObjectID] NVARCHAR(36) NOT NULL,
        [UserIdentifier] NVARCHAR(255) NOT NULL UNIQUE,
        PRIMARY KEY ([TenantID], [ObjectID]),
        FOREIGN KEY ([UserIdentifier]) REFERENCES [dbo].[Users]([UserIdentifier])
    );
END;

GO

IF DATABASE_PRINCIPAL_ID(N'db_user_manager') IS NOT NULL
    GRANT SELECT, INSERT ON [dbo].[UserIdentities] TO db_user_manager;

COMMIT TRANSACTION;
