-- Add explicit Entra account links without altering existing profiles or history.
SET ANSI_NULLS ON;
SET ANSI_PADDING ON;
SET ANSI_WARNINGS ON;
SET ARITHABORT ON;
SET CONCAT_NULL_YIELDS_NULL ON;
SET QUOTED_IDENTIFIER ON;
SET NUMERIC_ROUNDABORT OFF;
GO

IF COL_LENGTH('dbo.Users', 'EntraObjectID') IS NULL
    ALTER TABLE [dbo].[Users] ADD [EntraObjectID] NVARCHAR(36) NULL;

GO

IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE object_id = OBJECT_ID(N'dbo.Users') AND name = N'ux_users_entra_object_id'
)
    CREATE UNIQUE INDEX [ux_users_entra_object_id]
        ON [dbo].[Users] ([EntraObjectID]) WHERE [EntraObjectID] IS NOT NULL;
