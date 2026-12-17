CREATE TABLE [dbo].[Geography]
(
    [GeographyID] [int] NOT NULL,
    [City] [varchar](50) NULL
)
WITH (DISTRIBUTION = REPLICATE);
GO
EXEC sp_addextendedproperty @name = N'MS_Description', @value = N'Cities served by the fleet.',
    @level0type = N'SCHEMA', @level0name = N'dbo', @level1type = N'TABLE', @level1name = N'Geography';
GO
