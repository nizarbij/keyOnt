-- date dimension
CREATE TABLE [dbo].[Date] ([DateID] int NOT NULL, [Date] datetime NULL) WITH (DISTRIBUTION = REPLICATE);
